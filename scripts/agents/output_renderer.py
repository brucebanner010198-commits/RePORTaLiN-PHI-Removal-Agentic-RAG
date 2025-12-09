"""
Output Renderer

Renders various output formats (images, PDFs, Excel files) for display
in the Streamlit UI. Handles format conversion and preview generation.
"""

import sys
from pathlib import Path
from typing import Optional, Dict, Any, List, Union, Tuple
from dataclasses import dataclass
import base64
import io
import mimetypes
from datetime import datetime

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Optional imports
try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False


@dataclass
class RenderResult:
    """Result of rendering an output."""

    success: bool
    content_type: str

    # For display
    html: Optional[str] = None
    base64_data: Optional[str] = None
    text: Optional[str] = None

    # For download
    download_data: Optional[bytes] = None
    download_filename: Optional[str] = None

    # Metadata
    width: Optional[int] = None
    height: Optional[int] = None
    file_size: Optional[int] = None

    error: Optional[str] = None


class OutputRenderer:
    """
    Renders output artifacts for display.

    Supported formats:
    - Images: PNG, JPG, GIF, SVG
    - Documents: PDF
    - Data: CSV, Excel (XLSX), JSON
    - Text: Plain text, Markdown
    """

    # Supported MIME types
    SUPPORTED_TYPES = {
        # Images
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".svg": "image/svg+xml",
        ".webp": "image/webp",

        # Documents
        ".pdf": "application/pdf",

        # Data
        ".csv": "text/csv",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xls": "application/vnd.ms-excel",
        ".json": "application/json",
        ".jsonl": "application/jsonlines",

        # Text
        ".txt": "text/plain",
        ".md": "text/markdown",
        ".html": "text/html",
    }

    # Thumbnail settings
    THUMBNAIL_MAX_SIZE = (400, 400)

    def __init__(self, output_dir: Optional[Path] = None):
        """
        Initialize output renderer.

        Args:
            output_dir: Directory for saving rendered outputs
        """
        self.output_dir = output_dir or Path("./output")
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def get_mime_type(self, path: Union[str, Path]) -> str:
        """Get MIME type for a file path."""
        path = Path(path)
        ext = path.suffix.lower()

        return self.SUPPORTED_TYPES.get(ext, "application/octet-stream")

    def is_supported(self, path: Union[str, Path]) -> bool:
        """Check if file type is supported."""
        path = Path(path)
        return path.suffix.lower() in self.SUPPORTED_TYPES

    def render(self, path: Union[str, Path]) -> RenderResult:
        """
        Render a file for display.

        Args:
            path: Path to file to render

        Returns:
            RenderResult with display data
        """
        path = Path(path)

        if not path.exists():
            return RenderResult(
                success=False,
                content_type="error",
                error=f"File not found: {path}"
            )

        ext = path.suffix.lower()
        mime_type = self.get_mime_type(path)

        # Route to appropriate renderer
        if ext in [".png", ".jpg", ".jpeg", ".gif", ".webp"]:
            return self._render_image(path, mime_type)
        elif ext == ".svg":
            return self._render_svg(path)
        elif ext == ".pdf":
            return self._render_pdf(path)
        elif ext in [".csv", ".xlsx", ".xls"]:
            return self._render_tabular(path, ext)
        elif ext == ".json":
            return self._render_json(path)
        elif ext in [".txt", ".md"]:
            return self._render_text(path)
        elif ext == ".html":
            return self._render_html(path)
        else:
            return self._render_generic(path, mime_type)

    def _render_image(self, path: Path, mime_type: str) -> RenderResult:
        """Render an image file."""
        try:
            with open(path, "rb") as f:
                image_data = f.read()

            # Encode as base64
            b64_data = base64.b64encode(image_data).decode("utf-8")

            # Get dimensions if PIL available
            width, height = None, None
            if PIL_AVAILABLE:
                try:
                    with Image.open(path) as img:
                        width, height = img.size
                except Exception:
                    pass

            # Create HTML for display
            html = f'<img src="data:{mime_type};base64,{b64_data}" style="max-width:100%;" />'

            return RenderResult(
                success=True,
                content_type=mime_type,
                html=html,
                base64_data=b64_data,
                download_data=image_data,
                download_filename=path.name,
                width=width,
                height=height,
                file_size=len(image_data)
            )

        except Exception as e:
            return RenderResult(
                success=False,
                content_type="error",
                error=f"Failed to render image: {e}"
            )

    def _render_svg(self, path: Path) -> RenderResult:
        """Render an SVG file."""
        try:
            svg_content = path.read_text()

            # Sanitize SVG (basic - in production use a proper sanitizer)
            if "<script" in svg_content.lower():
                return RenderResult(
                    success=False,
                    content_type="error",
                    error="SVG contains potentially unsafe content"
                )

            return RenderResult(
                success=True,
                content_type="image/svg+xml",
                html=svg_content,
                text=svg_content,
                download_data=svg_content.encode("utf-8"),
                download_filename=path.name,
                file_size=len(svg_content)
            )

        except Exception as e:
            return RenderResult(
                success=False,
                content_type="error",
                error=f"Failed to render SVG: {e}"
            )

    def _render_pdf(self, path: Path) -> RenderResult:
        """Render a PDF file (as download link)."""
        try:
            with open(path, "rb") as f:
                pdf_data = f.read()

            b64_data = base64.b64encode(pdf_data).decode("utf-8")

            # Create embed or download link
            html = f'''
            <div style="border:1px solid #ccc; padding:10px; text-align:center;">
                <p>📄 PDF Document: {path.name}</p>
                <p>Size: {len(pdf_data) / 1024:.1f} KB</p>
                <a href="data:application/pdf;base64,{b64_data}"
                   download="{path.name}"
                   style="padding:10px 20px; background:#1E88E5; color:white;
                          text-decoration:none; border-radius:4px;">
                    Download PDF
                </a>
            </div>
            '''

            return RenderResult(
                success=True,
                content_type="application/pdf",
                html=html,
                base64_data=b64_data,
                download_data=pdf_data,
                download_filename=path.name,
                file_size=len(pdf_data)
            )

        except Exception as e:
            return RenderResult(
                success=False,
                content_type="error",
                error=f"Failed to render PDF: {e}"
            )

    def _render_tabular(self, path: Path, ext: str) -> RenderResult:
        """Render tabular data (CSV, Excel)."""
        if not PANDAS_AVAILABLE:
            return self._render_generic(path, self.get_mime_type(path))

        try:
            # Read data
            if ext == ".csv":
                df = pd.read_csv(path, nrows=100)  # Limit rows for preview
            else:
                df = pd.read_excel(path, nrows=100)

            # Create HTML table
            html = df.to_html(
                classes=["dataframe", "table", "table-striped"],
                max_rows=50,
                max_cols=20,
                escape=True
            )

            # Read full file for download
            with open(path, "rb") as f:
                file_data = f.read()

            return RenderResult(
                success=True,
                content_type=self.get_mime_type(path),
                html=f'''
                <div style="overflow-x:auto;">
                    <p><strong>Preview</strong> ({len(df)} rows shown, max 100)</p>
                    {html}
                </div>
                ''',
                text=df.to_string(),
                download_data=file_data,
                download_filename=path.name,
                file_size=len(file_data)
            )

        except Exception as e:
            return RenderResult(
                success=False,
                content_type="error",
                error=f"Failed to render tabular data: {e}"
            )

    def _render_json(self, path: Path) -> RenderResult:
        """Render JSON file."""
        try:
            import json

            content = path.read_text()
            data = json.loads(content)

            # Pretty print
            pretty_json = json.dumps(data, indent=2)

            # Create HTML with syntax highlighting (basic)
            html = f'''
            <pre style="background:#f5f5f5; padding:10px; overflow-x:auto;
                        border-radius:4px; max-height:400px;">
{self._escape_html(pretty_json[:10000])}
            </pre>
            '''

            if len(pretty_json) > 10000:
                html += f'<p><em>Truncated. Full size: {len(pretty_json)} characters</em></p>'

            return RenderResult(
                success=True,
                content_type="application/json",
                html=html,
                text=pretty_json,
                download_data=content.encode("utf-8"),
                download_filename=path.name,
                file_size=len(content)
            )

        except Exception as e:
            return RenderResult(
                success=False,
                content_type="error",
                error=f"Failed to render JSON: {e}"
            )

    def _render_text(self, path: Path) -> RenderResult:
        """Render text file."""
        try:
            content = path.read_text()

            # Determine if markdown
            is_markdown = path.suffix.lower() == ".md"

            if is_markdown:
                # Basic markdown rendering
                html = f'''
                <div class="markdown-content" style="padding:10px;">
                    <pre>{self._escape_html(content)}</pre>
                </div>
                '''
            else:
                html = f'''
                <pre style="background:#f5f5f5; padding:10px; overflow-x:auto;
                            border-radius:4px; max-height:400px;">
{self._escape_html(content[:10000])}
                </pre>
                '''

            return RenderResult(
                success=True,
                content_type="text/plain" if not is_markdown else "text/markdown",
                html=html,
                text=content,
                download_data=content.encode("utf-8"),
                download_filename=path.name,
                file_size=len(content)
            )

        except Exception as e:
            return RenderResult(
                success=False,
                content_type="error",
                error=f"Failed to render text: {e}"
            )

    def _render_html(self, path: Path) -> RenderResult:
        """Render HTML file."""
        try:
            content = path.read_text()

            # Wrap in iframe for safety
            b64_content = base64.b64encode(content.encode("utf-8")).decode("utf-8")

            html = f'''
            <iframe src="data:text/html;base64,{b64_content}"
                    style="width:100%; height:400px; border:1px solid #ccc;">
            </iframe>
            '''

            return RenderResult(
                success=True,
                content_type="text/html",
                html=html,
                text=content,
                download_data=content.encode("utf-8"),
                download_filename=path.name,
                file_size=len(content)
            )

        except Exception as e:
            return RenderResult(
                success=False,
                content_type="error",
                error=f"Failed to render HTML: {e}"
            )

    def _render_generic(self, path: Path, mime_type: str) -> RenderResult:
        """Render generic file as download."""
        try:
            with open(path, "rb") as f:
                file_data = f.read()

            html = f'''
            <div style="border:1px solid #ccc; padding:10px; text-align:center;">
                <p>📁 File: {path.name}</p>
                <p>Type: {mime_type}</p>
                <p>Size: {len(file_data) / 1024:.1f} KB</p>
            </div>
            '''

            return RenderResult(
                success=True,
                content_type=mime_type,
                html=html,
                download_data=file_data,
                download_filename=path.name,
                file_size=len(file_data)
            )

        except Exception as e:
            return RenderResult(
                success=False,
                content_type="error",
                error=f"Failed to read file: {e}"
            )

    def _escape_html(self, text: str) -> str:
        """Escape HTML special characters."""
        return (
            text
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("'", "&#39;")
        )

    def create_thumbnail(
        self,
        path: Union[str, Path],
        max_size: Tuple[int, int] = None
    ) -> Optional[RenderResult]:
        """
        Create a thumbnail for an image.

        Args:
            path: Path to image file
            max_size: Maximum thumbnail dimensions

        Returns:
            RenderResult with thumbnail, or None if not an image
        """
        if not PIL_AVAILABLE:
            return None

        path = Path(path)

        if path.suffix.lower() not in [".png", ".jpg", ".jpeg", ".gif", ".webp"]:
            return None

        max_size = max_size or self.THUMBNAIL_MAX_SIZE

        try:
            with Image.open(path) as img:
                img.thumbnail(max_size, Image.Resampling.LANCZOS)

                # Save to bytes
                buffer = io.BytesIO()
                img.save(buffer, format="PNG")
                thumb_data = buffer.getvalue()

            b64_data = base64.b64encode(thumb_data).decode("utf-8")

            return RenderResult(
                success=True,
                content_type="image/png",
                html=f'<img src="data:image/png;base64,{b64_data}" />',
                base64_data=b64_data,
                width=img.width,
                height=img.height
            )

        except Exception:
            return None

    def render_multiple(
        self,
        paths: List[Union[str, Path]]
    ) -> List[RenderResult]:
        """
        Render multiple files.

        Args:
            paths: List of file paths

        Returns:
            List of RenderResults
        """
        return [self.render(path) for path in paths]


# Export
__all__ = ["OutputRenderer", "RenderResult"]
