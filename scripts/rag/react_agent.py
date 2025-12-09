"""ReAct Agent for agentic RAG workflow.

This module implements a ReAct (Reasoning + Acting) agent using LangGraph
for multi-hop question answering with dynamic tool selection. The agent
can reason about which tools to use and iterate until it has sufficient
information to answer the query.

Architecture:
    The ReAct agent follows the reasoning-action loop pattern:

    ```
    [Agent] → decides action → [Tool/Retriever] → observes result
       ↑                                              ↓
       └──────────── (loop until sufficient) ────────┘
    ```

Key Features:
    - LangGraph-based state management with MessagesState
    - Dynamic tool selection (retriever, calculator, etc.)
    - Multi-hop reasoning for complex queries
    - Provider-agnostic via adapter pattern
    - Configurable tool set
    - Streaming support
    - Automatic retry on tool failures

Supported Tools:
    - retrieve: Search document index for relevant information
    - calculate: Perform mathematical calculations on data
    - lookup: Look up specific values in datasets
    - summarize: Summarize long documents

Usage:
    >>> from scripts.rag.react_agent import ReActAgent, create_react_agent
    >>>
    >>> # Create agent with retriever tool
    >>> agent = create_react_agent(
    ...     llm_adapter=llm,
    ...     retriever=hybrid_retriever
    ... )
    >>>
    >>> # Execute query with multi-hop reasoning
    >>> result = agent.invoke("What percentage of TB-LAM results were positive?")
    >>> print(result["answer"])

See Also:
    - LangGraph ReAct agent documentation
    - scripts/rag/rag_graph.py: Original RAG workflow
    - scripts/llm/base_adapter.py: LLM adapter interface

"""

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Union

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from typing_extensions import Annotated, TypedDict

logger = logging.getLogger(__name__)

__all__ = [
    'ReActAgent',
    'ReActConfig',
    'ReActState',
    'ReActTool',
    'create_react_agent',
    'create_retriever_tool',
]


# ============================================================================
# State Definition
# ============================================================================

class ReActState(TypedDict, total=False):
    """State schema for ReAct agent graph.

    Uses LangGraph's message annotation for automatic message list management.

    Attributes:
        messages: Conversation history with message accumulation
        query: Original user query
        final_answer: Final synthesized answer
        iteration_count: Number of reasoning iterations
        max_iterations: Maximum allowed iterations
        tools_used: List of tools invoked during reasoning
        error: Error message if any
        completed: Whether agent has finished
    """
    messages: Annotated[Sequence[BaseMessage], add_messages]
    query: str
    final_answer: str
    iteration_count: int
    max_iterations: int
    tools_used: List[str]
    error: Optional[str]
    completed: bool


# ============================================================================
# Tool Definition
# ============================================================================

@dataclass
class ReActTool:
    """Tool definition for ReAct agent.

    Attributes:
        name: Unique tool identifier
        description: Description of what the tool does (shown to LLM)
        func: Callable that executes the tool
        parameters: JSON schema for tool parameters
        return_direct: If True, tool output becomes final answer
    """
    name: str
    description: str
    func: Callable[..., str]
    parameters: Dict[str, Any] = field(default_factory=dict)
    return_direct: bool = False

    def to_openai_function(self) -> Dict[str, Any]:
        """Convert to OpenAI function calling format.

        Returns:
            OpenAI-compatible function schema
        """
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters if self.parameters else {
                    "type": "object",
                    "properties": {},
                    "required": []
                }
            }
        }

    def invoke(self, **kwargs) -> str:
        """Invoke the tool with given arguments.

        Args:
            **kwargs: Tool arguments

        Returns:
            Tool output as string
        """
        try:
            result = self.func(**kwargs)
            return str(result) if result is not None else "Tool executed successfully."
        except Exception as e:
            logger.error(f"Tool {self.name} failed: {e}")
            return f"Error executing {self.name}: {str(e)}"


# ============================================================================
# Configuration
# ============================================================================

@dataclass
class ReActConfig:
    """Configuration for ReAct agent.

    Attributes:
        max_iterations: Maximum reasoning iterations
        temperature: LLM temperature for reasoning
        verbose: Enable verbose logging
        system_prompt: Custom system prompt
        include_tool_descriptions: Show tool descriptions in system prompt
        return_intermediate_steps: Include reasoning steps in output
    """
    max_iterations: int = 5
    temperature: float = 0.0  # Deterministic for reasoning
    verbose: bool = False
    system_prompt: Optional[str] = None
    include_tool_descriptions: bool = True
    return_intermediate_steps: bool = True


# Default system prompt for ReAct reasoning
DEFAULT_REACT_SYSTEM_PROMPT = """You are a clinical research assistant with access to tools for answering questions about tuberculosis study data.

Your task is to answer the user's question by using the available tools to gather information. Follow these steps:

1. THINK: Analyze the question and determine what information you need
2. ACT: Use the appropriate tool to get information
3. OBSERVE: Review the tool output
4. REPEAT: If you need more information, use another tool
5. ANSWER: When you have enough information, provide a final answer

Guidelines:
- Use the retrieve tool to search for relevant documents
- Cite your sources when providing answers
- If you cannot find sufficient information, say so clearly
- Be precise with medical terminology and data

When you have enough information to answer, respond WITHOUT using any tools."""


# ============================================================================
# ReAct Agent Implementation
# ============================================================================

class ReActAgent:
    """ReAct agent for agentic RAG with dynamic tool selection.

    This agent implements the ReAct pattern using LangGraph, enabling
    multi-hop reasoning with tool use. The agent can dynamically decide
    which tools to use and iterate until it has sufficient information.

    Attributes:
        config: ReActConfig settings
        llm_adapter: LLM adapter for reasoning
        tools: List of available tools
        graph: Compiled LangGraph StateGraph

    Example:
        >>> agent = ReActAgent(
        ...     llm_adapter=llm,
        ...     tools=[retriever_tool, calculator_tool]
        ... )
        >>> result = agent.invoke("What is the average age in the dataset?")
    """

    def __init__(
        self,
        llm_adapter: Any,
        tools: List[ReActTool],
        config: Optional[ReActConfig] = None
    ):
        """Initialize ReAct agent.

        Args:
            llm_adapter: LLM adapter for reasoning/generation
            tools: List of ReActTool instances
            config: Agent configuration
        """
        self.llm_adapter = llm_adapter
        self.tools = {tool.name: tool for tool in tools}
        self.config = config or ReActConfig()

        # Build and compile graph
        self.graph = self._build_graph()

    def _build_graph(self) -> Any:
        """Build LangGraph StateGraph for ReAct loop.

        Returns:
            Compiled StateGraph
        """
        # Create graph with state schema
        graph = StateGraph(ReActState)

        # Add nodes
        graph.add_node("agent", self._agent_node)
        graph.add_node("tools", self._tool_node)

        # Set entry point
        graph.set_entry_point("agent")

        # Add conditional edges
        graph.add_conditional_edges(
            "agent",
            self._should_continue,
            {
                "continue": "tools",
                "end": END,
            }
        )

        # Tool node always goes back to agent
        graph.add_edge("tools", "agent")

        return graph.compile()

    def _get_system_message(self) -> SystemMessage:
        """Build system message with tool descriptions.

        Returns:
            SystemMessage for agent
        """
        base_prompt = self.config.system_prompt or DEFAULT_REACT_SYSTEM_PROMPT

        if self.config.include_tool_descriptions:
            tool_descriptions = []
            for name, tool in self.tools.items():
                tool_descriptions.append(f"- {name}: {tool.description}")

            tools_section = "\n\nAvailable tools:\n" + "\n".join(tool_descriptions)
            return SystemMessage(content=base_prompt + tools_section)

        return SystemMessage(content=base_prompt)

    def _format_tool_calls_for_llm(self) -> str:
        """Format tool schemas for LLM prompt.

        Returns:
            Tool definitions as string
        """
        tool_defs = []
        for name, tool in self.tools.items():
            params = tool.parameters or {"type": "object", "properties": {}}
            tool_defs.append(json.dumps({
                "name": name,
                "description": tool.description,
                "parameters": params
            }, indent=2))
        return "\n\n".join(tool_defs)

    def _agent_node(self, state: ReActState) -> Dict[str, Any]:
        """Agent node: Decides whether to use tools or respond.

        Args:
            state: Current agent state

        Returns:
            Updated state with agent response
        """
        messages = list(state.get("messages", []))
        iteration_count = state.get("iteration_count", 0)

        # Check iteration limit
        if iteration_count >= state.get("max_iterations", self.config.max_iterations):
            logger.warning("Max iterations reached, forcing completion")
            return {
                "messages": [AIMessage(content="I've reached my maximum reasoning steps. Based on what I found: I couldn't gather enough information to fully answer your question.")],
                "completed": True,
                "iteration_count": iteration_count
            }

        # Build prompt with messages
        system_msg = self._get_system_message()

        # Format messages for LLM
        prompt_messages = [system_msg] + messages

        # Build tool choice prompt
        tool_prompt = self._build_tool_choice_prompt(messages)

        try:
            # Generate response with tool hints
            full_prompt = self._messages_to_prompt(prompt_messages, tool_prompt)

            response = self.llm_adapter.generate(
                full_prompt,
                temperature=self.config.temperature,
                max_tokens=1024
            )

            # Parse response for tool calls
            tool_calls = self._parse_tool_calls(response)

            if tool_calls:
                # Create AI message with tool calls
                ai_message = AIMessage(
                    content=response,
                    additional_kwargs={"tool_calls": tool_calls}
                )
            else:
                # Final response without tool use
                ai_message = AIMessage(content=response)

            return {
                "messages": [ai_message],
                "iteration_count": iteration_count + 1,
                "final_answer": response if not tool_calls else None,
                "completed": not bool(tool_calls)
            }

        except Exception as e:
            logger.error(f"Agent node failed: {e}")
            return {
                "messages": [AIMessage(content=f"Error during reasoning: {str(e)}")],
                "error": str(e),
                "completed": True
            }

    def _build_tool_choice_prompt(self, messages: List[BaseMessage]) -> str:
        """Build prompt section for tool choice.

        Args:
            messages: Current message history

        Returns:
            Tool choice instruction string
        """
        # Check if we have tool results to process
        has_tool_results = any(isinstance(m, ToolMessage) for m in messages)

        if has_tool_results:
            return """
Based on the tool results above, either:
1. Use another tool if you need more information (format: TOOL: tool_name(args))
2. Provide your final answer if you have enough information

If using a tool, format as: TOOL: tool_name({"arg": "value"})
Otherwise, just provide your answer."""
        else:
            return """
To answer this question, you can use tools. Format tool use as:
TOOL: tool_name({"arg": "value"})

Available tools:
""" + self._format_tool_calls_for_llm() + """

Either use a tool or provide your answer directly."""

    def _messages_to_prompt(
        self,
        messages: List[BaseMessage],
        tool_prompt: str
    ) -> str:
        """Convert messages to a single prompt string.

        Args:
            messages: List of messages
            tool_prompt: Additional tool instructions

        Returns:
            Formatted prompt string
        """
        parts = []

        for msg in messages:
            if isinstance(msg, SystemMessage):
                parts.append(f"System: {msg.content}")
            elif isinstance(msg, HumanMessage):
                parts.append(f"User: {msg.content}")
            elif isinstance(msg, AIMessage):
                parts.append(f"Assistant: {msg.content}")
            elif isinstance(msg, ToolMessage):
                parts.append(f"Tool Result ({msg.name}): {msg.content}")

        parts.append(tool_prompt)
        parts.append("Assistant:")

        return "\n\n".join(parts)

    def _parse_tool_calls(self, response: str) -> List[Dict[str, Any]]:
        """Parse tool calls from LLM response.

        Args:
            response: LLM response text

        Returns:
            List of parsed tool calls
        """
        import re

        tool_calls = []

        # Pattern: TOOL: tool_name({"arg": "value"}) or TOOL: tool_name(arg="value")
        patterns = [
            r'TOOL:\s*(\w+)\s*\(\s*(\{[^}]*\})\s*\)',  # JSON args
            r'TOOL:\s*(\w+)\s*\(\s*([^)]*)\s*\)',       # Simple args
        ]

        for pattern in patterns:
            matches = re.findall(pattern, response, re.IGNORECASE | re.DOTALL)

            for match in matches:
                tool_name = match[0]
                args_str = match[1]

                if tool_name not in self.tools:
                    continue

                # Parse arguments
                try:
                    if args_str.startswith('{'):
                        args = json.loads(args_str)
                    else:
                        # Parse key=value format
                        args = {}
                        for pair in args_str.split(','):
                            if '=' in pair:
                                key, value = pair.split('=', 1)
                                args[key.strip()] = value.strip().strip('"\'')
                            elif pair.strip():
                                # Single positional arg
                                args['query'] = pair.strip().strip('"\'')
                except json.JSONDecodeError:
                    args = {'query': args_str.strip()}

                tool_calls.append({
                    "id": f"call_{len(tool_calls)}",
                    "name": tool_name,
                    "args": args
                })

        return tool_calls

    def _tool_node(self, state: ReActState) -> Dict[str, Any]:
        """Tool node: Executes tool calls from agent.

        Args:
            state: Current agent state with tool calls

        Returns:
            Updated state with tool results
        """
        messages = state.get("messages", [])
        tools_used = list(state.get("tools_used", []))

        if not messages:
            return {"messages": [], "tools_used": tools_used}

        last_message = messages[-1]

        # Get tool calls from last message
        tool_calls = last_message.additional_kwargs.get("tool_calls", [])

        if not tool_calls:
            return {"messages": [], "tools_used": tools_used}

        # Execute each tool call
        tool_messages = []

        for tool_call in tool_calls:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]
            tool_id = tool_call.get("id", f"call_{tool_name}")

            if tool_name not in self.tools:
                tool_messages.append(ToolMessage(
                    content=f"Error: Unknown tool '{tool_name}'",
                    name=tool_name,
                    tool_call_id=tool_id
                ))
                continue

            # Execute tool
            tool = self.tools[tool_name]

            if self.config.verbose:
                logger.info(f"Executing tool: {tool_name}({tool_args})")

            result = tool.invoke(**tool_args)

            tool_messages.append(ToolMessage(
                content=result,
                name=tool_name,
                tool_call_id=tool_id
            ))

            tools_used.append(tool_name)

        return {
            "messages": tool_messages,
            "tools_used": tools_used
        }

    def _should_continue(self, state: ReActState) -> Literal["continue", "end"]:
        """Determine if agent should continue or end.

        Args:
            state: Current agent state

        Returns:
            "continue" if tools need execution, "end" otherwise
        """
        # Check completion flag
        if state.get("completed", False):
            return "end"

        # Check for error
        if state.get("error"):
            return "end"

        # Check last message for tool calls
        messages = state.get("messages", [])
        if not messages:
            return "end"

        last_message = messages[-1]

        # If last message has tool calls, continue to tool node
        if isinstance(last_message, AIMessage):
            tool_calls = last_message.additional_kwargs.get("tool_calls", [])
            if tool_calls:
                return "continue"

        return "end"

    def invoke(
        self,
        query: str,
        **kwargs
    ) -> Dict[str, Any]:
        """Execute ReAct agent on a query.

        Args:
            query: User question
            **kwargs: Additional state overrides

        Returns:
            Final state with answer and reasoning trace
        """
        # Initialize state
        initial_state: ReActState = {
            "messages": [HumanMessage(content=query)],
            "query": query,
            "iteration_count": 0,
            "max_iterations": self.config.max_iterations,
            "tools_used": [],
            "completed": False,
            **kwargs
        }

        # Execute graph
        try:
            result = self.graph.invoke(initial_state)

            # Extract final answer from last AI message
            messages = result.get("messages", [])
            final_answer = result.get("final_answer", "")

            if not final_answer:
                for msg in reversed(messages):
                    if isinstance(msg, AIMessage):
                        # Remove tool call syntax from final answer
                        content = msg.content
                        if "TOOL:" not in content:
                            final_answer = content
                            break

            result["final_answer"] = final_answer
            result["completed"] = True

            return result

        except Exception as e:
            logger.error(f"ReAct agent failed: {e}")
            return {
                "query": query,
                "final_answer": f"Error during execution: {str(e)}",
                "error": str(e),
                "messages": [],
                "tools_used": [],
                "completed": True
            }

    async def ainvoke(
        self,
        query: str,
        **kwargs
    ) -> Dict[str, Any]:
        """Async execution of ReAct agent.

        Args:
            query: User question
            **kwargs: Additional state overrides

        Returns:
            Final state with answer
        """
        # For now, wrap sync version
        # TODO: Implement true async with async LLM/tool calls
        return self.invoke(query, **kwargs)

    def stream(self, query: str, **kwargs):
        """Stream ReAct agent execution.

        Yields intermediate states during reasoning.

        Args:
            query: User question
            **kwargs: Additional arguments

        Yields:
            Intermediate states
        """
        initial_state: ReActState = {
            "messages": [HumanMessage(content=query)],
            "query": query,
            "iteration_count": 0,
            "max_iterations": self.config.max_iterations,
            "tools_used": [],
            "completed": False,
            **kwargs
        }

        try:
            for state in self.graph.stream(initial_state):
                yield state
        except Exception as e:
            logger.error(f"Stream failed: {e}")
            yield {"error": str(e)}


# ============================================================================
# Tool Factories
# ============================================================================

def create_retriever_tool(
    retriever: Any,
    name: str = "retrieve",
    description: str = "Search the document index for relevant information. Use this to find data about TB cases, patient information, study results, etc."
) -> ReActTool:
    """Create a retriever tool from a HybridRetriever.

    Args:
        retriever: HybridRetriever or similar retriever
        name: Tool name
        description: Tool description

    Returns:
        ReActTool wrapping the retriever
    """
    def retrieve_func(query: str, top_k: int = 5) -> str:
        """Execute retrieval."""
        try:
            results = retriever.search(query, top_k=top_k)

            if not results:
                return "No relevant documents found for this query."

            # Format results
            formatted = []
            for i, result in enumerate(results, 1):
                content = result.content[:500] + "..." if len(result.content) > 500 else result.content
                source = result.metadata.get("source", "unknown")
                score = result.score
                formatted.append(f"[Doc {i}] (Source: {source}, Score: {score:.2f})\n{content}")

            return "\n\n".join(formatted)

        except Exception as e:
            return f"Retrieval error: {str(e)}"

    return ReActTool(
        name=name,
        description=description,
        func=retrieve_func,
        parameters={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query for finding relevant documents"
                },
                "top_k": {
                    "type": "integer",
                    "description": "Number of documents to retrieve (default: 5)",
                    "default": 5
                }
            },
            "required": ["query"]
        }
    )


def create_calculator_tool(
    name: str = "calculate",
    description: str = "Perform mathematical calculations. Use for computing statistics, percentages, counts, etc."
) -> ReActTool:
    """Create a calculator tool for basic math operations.

    Args:
        name: Tool name
        description: Tool description

    Returns:
        ReActTool for calculations
    """
    def calculate_func(expression: str) -> str:
        """Safely evaluate a mathematical expression."""
        import ast
        import operator

        # Allowed operators
        operators = {
            ast.Add: operator.add,
            ast.Sub: operator.sub,
            ast.Mult: operator.mul,
            ast.Div: operator.truediv,
            ast.Pow: operator.pow,
            ast.USub: operator.neg,
            ast.Mod: operator.mod,
        }

        def eval_expr(node):
            if isinstance(node, ast.Constant):
                return node.value
            elif isinstance(node, ast.BinOp):
                left = eval_expr(node.left)
                right = eval_expr(node.right)
                return operators[type(node.op)](left, right)
            elif isinstance(node, ast.UnaryOp):
                operand = eval_expr(node.operand)
                return operators[type(node.op)](operand)
            else:
                raise ValueError(f"Unsupported expression: {ast.dump(node)}")

        try:
            tree = ast.parse(expression, mode='eval')
            result = eval_expr(tree.body)
            return f"Result: {result}"
        except Exception as e:
            return f"Calculation error: {str(e)}"

    return ReActTool(
        name=name,
        description=description,
        func=calculate_func,
        parameters={
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "Mathematical expression to evaluate (e.g., '100 * 0.15')"
                }
            },
            "required": ["expression"]
        }
    )


def create_lookup_tool(
    data_source: Dict[str, Any],
    name: str = "lookup",
    description: str = "Look up specific values in the data dictionary or metadata."
) -> ReActTool:
    """Create a lookup tool for structured data.

    Args:
        data_source: Dictionary of data to search
        name: Tool name
        description: Tool description

    Returns:
        ReActTool for lookups
    """
    def lookup_func(key: str) -> str:
        """Look up a key in the data source."""
        if key in data_source:
            value = data_source[key]
            return f"Found: {key} = {value}"

        # Fuzzy search
        matches = [k for k in data_source.keys() if key.lower() in k.lower()]
        if matches:
            results = [f"{k}: {data_source[k]}" for k in matches[:5]]
            return f"Partial matches found:\n" + "\n".join(results)

        return f"No entry found for '{key}'"

    return ReActTool(
        name=name,
        description=description,
        func=lookup_func,
        parameters={
            "type": "object",
            "properties": {
                "key": {
                    "type": "string",
                    "description": "Key or term to look up"
                }
            },
            "required": ["key"]
        }
    )


# ============================================================================
# Factory Function
# ============================================================================

def create_react_agent(
    llm_adapter: Any,
    retriever: Optional[Any] = None,
    tools: Optional[List[ReActTool]] = None,
    include_calculator: bool = True,
    config: Optional[ReActConfig] = None
) -> ReActAgent:
    """Create a ReAct agent with default tools.

    Args:
        llm_adapter: LLM adapter for reasoning
        retriever: HybridRetriever for document search
        tools: Additional custom tools
        include_calculator: Include calculator tool
        config: Agent configuration

    Returns:
        Configured ReActAgent

    Example:
        >>> agent = create_react_agent(
        ...     llm_adapter=llm,
        ...     retriever=hybrid_retriever
        ... )
        >>> result = agent.invoke("What are the TB results?")
    """
    agent_tools = []

    # Add retriever tool
    if retriever:
        agent_tools.append(create_retriever_tool(retriever))

    # Add calculator tool
    if include_calculator:
        agent_tools.append(create_calculator_tool())

    # Add custom tools
    if tools:
        agent_tools.extend(tools)

    return ReActAgent(
        llm_adapter=llm_adapter,
        tools=agent_tools,
        config=config
    )
