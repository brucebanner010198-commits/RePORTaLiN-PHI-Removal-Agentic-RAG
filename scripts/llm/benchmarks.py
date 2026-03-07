"""
Performance Benchmarks for LLM Adapters

TASK-025: Write performance benchmarks for inference speed, memory usage,
and throughput across all supported LLM providers.

Usage:
    python -m scripts.llm.benchmarks --provider llamacpp
    python -m scripts.llm.benchmarks --provider openai --api-key sk-...
    python -m scripts.llm.benchmarks --all
"""

import argparse
import asyncio
import gc
import json
import os
import platform
import statistics
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import contextlib

from config import (
    LLM_PROVIDER,
)


@dataclass
class BenchmarkResult:
    """Result of a single benchmark run."""

    provider: str
    model: str
    test_name: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: float
    tokens_per_second: float
    time_to_first_token_ms: float | None = None
    memory_usage_mb: float | None = None
    success: bool = True
    error: str | None = None


@dataclass
class BenchmarkSuite:
    """Collection of benchmark results."""

    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    system_info: dict[str, Any] = field(default_factory=dict)
    results: list[BenchmarkResult] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    def add_result(self, result: BenchmarkResult):
        self.results.append(result)

    def compute_summary(self):
        """Compute summary statistics for all results."""
        if not self.results:
            return

        successful = [r for r in self.results if r.success]
        if not successful:
            return

        latencies = [r.latency_ms for r in successful]
        tps = [r.tokens_per_second for r in successful]

        self.summary = {
            "total_runs": len(self.results),
            "successful_runs": len(successful),
            "failed_runs": len(self.results) - len(successful),
            "latency_ms": {
                "min": min(latencies),
                "max": max(latencies),
                "mean": statistics.mean(latencies),
                "median": statistics.median(latencies),
                "stdev": statistics.stdev(latencies) if len(latencies) > 1 else 0,
            },
            "tokens_per_second": {
                "min": min(tps),
                "max": max(tps),
                "mean": statistics.mean(tps),
                "median": statistics.median(tps),
                "stdev": statistics.stdev(tps) if len(tps) > 1 else 0,
            },
        }

        # Add TTFT stats if available
        ttft = [r.time_to_first_token_ms for r in successful if r.time_to_first_token_ms]
        if ttft:
            self.summary["time_to_first_token_ms"] = {
                "min": min(ttft),
                "max": max(ttft),
                "mean": statistics.mean(ttft),
                "median": statistics.median(ttft),
            }

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "timestamp": self.timestamp,
            "system_info": self.system_info,
            "results": [asdict(r) for r in self.results],
            "summary": self.summary,
        }


def get_system_info() -> dict[str, Any]:
    """Collect system information for benchmark context."""
    info = {
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "processor": platform.processor(),
        "machine": platform.machine(),
    }

    # Try to get memory info
    try:
        import psutil

        mem = psutil.virtual_memory()
        info["total_memory_gb"] = round(mem.total / (1024**3), 2)
        info["available_memory_gb"] = round(mem.available / (1024**3), 2)
    except ImportError:
        pass

    # Try to get GPU info
    try:
        import torch

        if torch.cuda.is_available():
            info["cuda_available"] = True
            info["cuda_device"] = torch.cuda.get_device_name(0)
            info["cuda_memory_gb"] = round(
                torch.cuda.get_device_properties(0).total_memory / (1024**3), 2
            )
        elif torch.backends.mps.is_available():
            info["mps_available"] = True
        else:
            info["gpu_available"] = False
    except ImportError:
        pass

    return info


def get_memory_usage_mb() -> float | None:
    """Get current process memory usage in MB."""
    try:
        import psutil

        process = psutil.Process(os.getpid())
        return process.memory_info().rss / (1024 * 1024)
    except ImportError:
        return None


# Test prompts of varying complexity
TEST_PROMPTS = {
    "short": {
        "prompt": "What is 2 + 2?",
        "expected_tokens": 10,
    },
    "medium": {
        "prompt": "Explain the process of photosynthesis in plants. Include the key steps and chemical equations involved.",
        "expected_tokens": 150,
    },
    "long": {
        "prompt": """You are a medical research assistant. Analyze the following clinical scenario and provide a detailed assessment:

A 45-year-old patient presents with persistent cough for 3 weeks, night sweats, weight loss of 5kg over the past month, and fatigue. The patient has a history of travel to endemic TB regions. Chest X-ray shows upper lobe infiltrates.

Please provide:
1. Differential diagnosis ranked by likelihood
2. Recommended diagnostic tests
3. Initial management plan
4. Patient counseling points""",
        "expected_tokens": 500,
    },
    "code": {
        "prompt": "Write a Python function that implements binary search on a sorted list. Include docstring and type hints.",
        "expected_tokens": 200,
    },
}


class LLMBenchmark:
    """Benchmark runner for LLM adapters."""

    def __init__(
        self,
        provider: str,
        model: str | None = None,
        num_runs: int = 3,
        warmup_runs: int = 1,
        max_tokens: int = 256,
    ):
        self.provider = provider
        self.model = model
        self.num_runs = num_runs
        self.warmup_runs = warmup_runs
        self.max_tokens = max_tokens
        self.adapter = None
        self.suite = BenchmarkSuite(system_info=get_system_info())

    async def setup(self):
        """Initialize the LLM adapter."""
        from scripts.llm.adapter_factory import create_adapter

        print(f"\n🔧 Setting up {self.provider} adapter...")

        try:
            self.adapter = create_adapter(provider=self.provider)

            # Validate connection
            is_valid = await self.adapter.validate_connection()
            if not is_valid:
                raise RuntimeError(f"Failed to validate {self.provider} connection")

            self.model = getattr(self.adapter, "model", self.provider)
            print(f"✅ Adapter ready: {self.model}")

        except Exception as e:
            print(f"❌ Failed to setup adapter: {e}")
            raise

    async def cleanup(self):
        """Clean up resources."""
        if self.adapter:
            with contextlib.suppress(Exception):
                await self.adapter.close()
        gc.collect()

    async def run_single_benchmark(
        self,
        test_name: str,
        prompt: str,
        expected_tokens: int,
    ) -> BenchmarkResult:
        """Run a single benchmark test."""

        memory_before = get_memory_usage_mb()

        try:
            # Measure generation
            start_time = time.perf_counter()

            response = await self.adapter.generate(
                prompt=prompt,
                max_tokens=min(self.max_tokens, expected_tokens),
                temperature=0.7,
            )

            end_time = time.perf_counter()
            latency_ms = (end_time - start_time) * 1000

            # Calculate metrics
            prompt_tokens = response.usage.get("prompt_tokens", 0) if response.usage else 0
            completion_tokens = response.usage.get("completion_tokens", 0) if response.usage else 0
            total_tokens = response.usage.get("total_tokens", 0) if response.usage else 0

            # Estimate if not provided
            if total_tokens == 0:
                prompt_tokens = len(prompt.split()) * 1.3  # rough estimate
                completion_tokens = len(response.content.split()) * 1.3
                total_tokens = prompt_tokens + completion_tokens

            tokens_per_second = completion_tokens / (latency_ms / 1000) if latency_ms > 0 else 0

            memory_after = get_memory_usage_mb()
            memory_delta = (
                (memory_after - memory_before) if memory_before and memory_after else None
            )

            return BenchmarkResult(
                provider=self.provider,
                model=self.model,
                test_name=test_name,
                prompt_tokens=int(prompt_tokens),
                completion_tokens=int(completion_tokens),
                total_tokens=int(total_tokens),
                latency_ms=round(latency_ms, 2),
                tokens_per_second=round(tokens_per_second, 2),
                memory_usage_mb=round(memory_delta, 2) if memory_delta else None,
                success=True,
            )

        except Exception as e:
            return BenchmarkResult(
                provider=self.provider,
                model=self.model or "unknown",
                test_name=test_name,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                latency_ms=0,
                tokens_per_second=0,
                success=False,
                error=str(e),
            )

    async def run_streaming_benchmark(
        self,
        test_name: str,
        prompt: str,
    ) -> BenchmarkResult:
        """Run a streaming benchmark to measure TTFT."""

        try:
            start_time = time.perf_counter()
            first_token_time = None
            token_count = 0
            content = ""

            async for chunk in self.adapter.stream_generate(
                prompt=prompt,
                max_tokens=self.max_tokens,
                temperature=0.7,
            ):
                if first_token_time is None:
                    first_token_time = time.perf_counter()
                token_count += 1
                content += chunk

            end_time = time.perf_counter()

            latency_ms = (end_time - start_time) * 1000
            ttft_ms = ((first_token_time - start_time) * 1000) if first_token_time else None
            tokens_per_second = token_count / (latency_ms / 1000) if latency_ms > 0 else 0

            return BenchmarkResult(
                provider=self.provider,
                model=self.model,
                test_name=f"{test_name}_streaming",
                prompt_tokens=len(prompt.split()),
                completion_tokens=token_count,
                total_tokens=len(prompt.split()) + token_count,
                latency_ms=round(latency_ms, 2),
                tokens_per_second=round(tokens_per_second, 2),
                time_to_first_token_ms=round(ttft_ms, 2) if ttft_ms else None,
                success=True,
            )

        except Exception as e:
            return BenchmarkResult(
                provider=self.provider,
                model=self.model or "unknown",
                test_name=f"{test_name}_streaming",
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                latency_ms=0,
                tokens_per_second=0,
                success=False,
                error=str(e),
            )

    async def run_all_benchmarks(self) -> BenchmarkSuite:
        """Run all benchmark tests."""

        await self.setup()

        try:
            # Warmup runs
            print(f"\n🔥 Running {self.warmup_runs} warmup run(s)...")
            for _ in range(self.warmup_runs):
                await self.run_single_benchmark(
                    "warmup",
                    TEST_PROMPTS["short"]["prompt"],
                    TEST_PROMPTS["short"]["expected_tokens"],
                )

            # Main benchmark runs
            print(f"\n📊 Running {self.num_runs} benchmark run(s) per test...")

            for test_name, test_data in TEST_PROMPTS.items():
                print(f"\n  Testing: {test_name}")

                for run in range(self.num_runs):
                    # Standard generation
                    result = await self.run_single_benchmark(
                        f"{test_name}_run{run + 1}",
                        test_data["prompt"],
                        test_data["expected_tokens"],
                    )
                    self.suite.add_result(result)

                    status = "✓" if result.success else "✗"
                    print(
                        f"    Run {run + 1}: {status} {result.latency_ms:.0f}ms, {result.tokens_per_second:.1f} tok/s"
                    )

                # One streaming test per prompt type
                if hasattr(self.adapter, "stream_generate"):
                    stream_result = await self.run_streaming_benchmark(
                        test_name,
                        test_data["prompt"],
                    )
                    self.suite.add_result(stream_result)
                    if stream_result.time_to_first_token_ms:
                        print(f"    Streaming: TTFT={stream_result.time_to_first_token_ms:.0f}ms")

            # Compute summary
            self.suite.compute_summary()

        finally:
            await self.cleanup()

        return self.suite

    def print_summary(self):
        """Print benchmark summary to console."""

        print("\n" + "=" * 60)
        print(f"  BENCHMARK SUMMARY: {self.provider.upper()}")
        print("=" * 60)

        if not self.suite.summary:
            print("  No successful benchmark runs.")
            return

        s = self.suite.summary

        print(f"\n  Model: {self.model}")
        print(f"  Total Runs: {s['total_runs']} ({s['successful_runs']} successful)")

        print("\n  Latency (ms):")
        print(f"    Min:    {s['latency_ms']['min']:.1f}")
        print(f"    Max:    {s['latency_ms']['max']:.1f}")
        print(f"    Mean:   {s['latency_ms']['mean']:.1f}")
        print(f"    Median: {s['latency_ms']['median']:.1f}")

        print("\n  Throughput (tokens/sec):")
        print(f"    Min:    {s['tokens_per_second']['min']:.1f}")
        print(f"    Max:    {s['tokens_per_second']['max']:.1f}")
        print(f"    Mean:   {s['tokens_per_second']['mean']:.1f}")
        print(f"    Median: {s['tokens_per_second']['median']:.1f}")

        if "time_to_first_token_ms" in s:
            print("\n  Time to First Token (ms):")
            print(f"    Min:    {s['time_to_first_token_ms']['min']:.1f}")
            print(f"    Max:    {s['time_to_first_token_ms']['max']:.1f}")
            print(f"    Mean:   {s['time_to_first_token_ms']['mean']:.1f}")

        print("\n" + "=" * 60)

    def save_results(self, output_path: Path | None = None):
        """Save benchmark results to JSON file."""

        if output_path is None:
            output_dir = PROJECT_ROOT / "output" / "benchmarks"
            output_dir.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_path = output_dir / f"benchmark_{self.provider}_{timestamp}.json"

        with open(output_path, "w") as f:
            json.dump(self.suite.to_dict(), f, indent=2)

        print(f"\n💾 Results saved to: {output_path}")
        return output_path


async def run_benchmarks(
    provider: str,
    num_runs: int = 3,
    warmup_runs: int = 1,
    max_tokens: int = 256,
    save: bool = True,
) -> BenchmarkSuite:
    """Run benchmarks for a specific provider."""

    benchmark = LLMBenchmark(
        provider=provider,
        num_runs=num_runs,
        warmup_runs=warmup_runs,
        max_tokens=max_tokens,
    )

    suite = await benchmark.run_all_benchmarks()
    benchmark.print_summary()

    if save:
        benchmark.save_results()

    return suite


async def run_all_providers(
    providers: list[str] | None = None, **kwargs
) -> dict[str, BenchmarkSuite]:
    """Run benchmarks for multiple providers."""

    if providers is None:
        providers = ["llamacpp"]  # Default to local provider

    results = {}

    for provider in providers:
        print(f"\n{'#' * 60}")
        print(f"  BENCHMARKING: {provider.upper()}")
        print(f"{'#' * 60}")

        try:
            suite = await run_benchmarks(provider=provider, **kwargs)
            results[provider] = suite
        except Exception as e:
            print(f"❌ Failed to benchmark {provider}: {e}")

    return results


def main():
    """CLI entry point."""

    parser = argparse.ArgumentParser(description="Run performance benchmarks for LLM adapters")
    parser.add_argument(
        "--provider",
        "-p",
        type=str,
        default=LLM_PROVIDER,
        choices=["openai", "anthropic", "google", "ollama", "llamacpp"],
        help="LLM provider to benchmark",
    )
    parser.add_argument(
        "--all",
        "-a",
        action="store_true",
        help="Run benchmarks for all configured providers",
    )
    parser.add_argument(
        "--runs",
        "-r",
        type=int,
        default=3,
        help="Number of benchmark runs per test",
    )
    parser.add_argument(
        "--warmup",
        "-w",
        type=int,
        default=1,
        help="Number of warmup runs",
    )
    parser.add_argument(
        "--max-tokens",
        "-t",
        type=int,
        default=256,
        help="Maximum tokens to generate",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Don't save results to file",
    )

    args = parser.parse_args()

    print("\n🚀 LLM Performance Benchmarks")
    print("=" * 40)

    if args.all:
        # Run all available providers
        asyncio.run(
            run_all_providers(
                num_runs=args.runs,
                warmup_runs=args.warmup,
                max_tokens=args.max_tokens,
                save=not args.no_save,
            )
        )
    else:
        # Run single provider
        asyncio.run(
            run_benchmarks(
                provider=args.provider,
                num_runs=args.runs,
                warmup_runs=args.warmup,
                max_tokens=args.max_tokens,
                save=not args.no_save,
            )
        )

    print("\n✅ Benchmarking complete!")


if __name__ == "__main__":
    main()
