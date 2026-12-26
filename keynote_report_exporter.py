"""macOS Keynote (.key) Quick Summary Report exporter using AppleScript automation.

Generates exact 1920x1080 white slides matching ``Cosmetic summary template.key``:
- Top-left mixed-color title (``Helvetica Neue`` 48 pt, ``#4294F7`` + ``#919191``)
- Top-right ``#DEEBFC`` metadata badge with editable text overlay
- Full-width horizontal divider line (``x=40..1880, y=108, 1.5pt, #B0B0B0``)
- Upper-left ``Failure rate`` / ``Findings`` summary block
- Upper-right JMP Tabulate PNG (aspect-fitted into ``pos=(1185,133), size=(710,207)``)
- Bottom-left Multi-Line PNG (``pos=(12,467), size=(953,595)``)
- Bottom-right Box Plot + Smoother PNG (``pos=(979,467), size=(926,595)``)
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Callable

from PIL import Image


def is_keynote_available() -> bool:
    """Return True when running on macOS with Keynote.app installed and osascript present."""
    if sys.platform != "darwin":
        return False
    return shutil.which("osascript") is not None and any(
        Path(p).exists()
        for p in (
            "/Applications/Keynote.app",
            "/System/Applications/Keynote.app",
            str(Path.home() / "Applications/Keynote.app"),
        )
    )


def _as_quote(text: str) -> str:
    """Safely quote a string for AppleScript source literals."""
    normalized = str(text or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    esc = normalized.replace("\\", "\\\\").replace('"', '\\"')
    # Split newlines using AppleScript return concatenation
    lines = esc.split("\n")
    return " & return & ".join(f'"{ln}"' for ln in lines)


def _hex_to_rgb16(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"{{{r * 257}, {g * 257}, {b * 257}}}"


def _fit_rect(img_w: int, img_h: int, box_x: int, box_y: int, box_w: int, box_h: int) -> tuple[int, int, int, int]:
    """Aspect-fit an image into (box_x, box_y, box_w, box_h), top-left/centered cleanly."""
    if img_w <= 0 or img_h <= 0:
        return box_x, box_y, box_w, box_h
    scale = min(box_w / float(img_w), box_h / float(img_h))
    w = max(1, int(round(img_w * scale)))
    h = max(1, int(round(img_h * scale)))
    x = box_x + (box_w - w) // 2
    y = box_y + (box_h - h) // 2
    return x, y, w, h


@dataclass
class KeynoteSlideSpec:
    """Data payload for one 1920x1080 Quick Summary Report Keynote slide."""

    project_build: str
    metric_title: str
    updated_by: str
    updated_on: str
    failure_rate_line: str
    findings_text: str = "• Blank"
    tabulate_png: bytes = b""
    multiline_png: bytes = b""
    boxplot_png: bytes = b""


def _build_applescript(
    slide_specs: list[KeynoteSlideSpec],
    asset_paths: list[dict[str, tuple[str, int, int, int, int]]],
    badge_bg_path: str,
    divider_path: str,
    output_key_path: str,
) -> str:
    c_blue_title = _hex_to_rgb16("#4294F7")
    c_gray_title = _hex_to_rgb16("#919191")
    c_badge_txt = _hex_to_rgb16("#54585E")
    c_hdr_blue = _hex_to_rgb16("#479FF8")
    c_body_dark = _hex_to_rgb16("#1D1D1F")

    parts: list[str] = [
        'tell application "Keynote"',
        "  try",
        '    set doc to make new document with properties {document theme:theme "White", width:1920, height:1080}',
        "  on error",
        "    set doc to make new document with properties {document theme:theme 1, width:1920, height:1080}",
        "  end try",
        "  try",
    ]

    for idx, (spec, assets) in enumerate(zip(slide_specs, asset_paths), 1):
        if idx == 1:
            parts.append("    set s to slide 1 of doc")
        else:
            parts.append("    set s to make new slide at end of slides of doc")
        parts.append("    try")
        parts.append('      set base layout of s to slide layout "Blank" of doc')
        parts.append("    on error")
        parts.append("      set base layout of s to last slide layout of doc")
        parts.append("    end try")
        parts.append("    tell s")

        # 1. Divider line (exact #B0B0B0 1.5pt rendered as crisp 2px bar at x=40..1880, y=108)
        parts.append(
            f'      make new image with properties {{file:(POSIX file {_as_quote(divider_path)}), position:{{40, 108}}, width:1840, height:2}}'
        )

        # 2. Top-right metadata badge (#DEEBFC rectangle + two crisp left-aligned single-line text items)
        parts.append(
            f'      make new image with properties {{file:(POSIX file {_as_quote(badge_bg_path)}), position:{{1577, 30}}, width:317, height:55}}'
        )
        parts.append(
            f'      set tBadge1 to make new text item with properties {{object text:{_as_quote("Last Updated by: " + spec.updated_by)}}}'
        )
        parts.append('      set font of object text of tBadge1 to "Helvetica"')
        parts.append("      set size of object text of tBadge1 to 17")
        parts.append(f"      set color of object text of tBadge1 to {c_badge_txt}")
        parts.append("      set position of tBadge1 to {1585, 34}")

        parts.append(
            f'      set tBadge2 to make new text item with properties {{object text:{_as_quote("Last Updated on: " + spec.updated_on)}}}'
        )
        parts.append('      set font of object text of tBadge2 to "Helvetica"')
        parts.append("      set size of object text of tBadge2 to 17")
        parts.append(f"      set color of object text of tBadge2 to {c_badge_txt}")
        parts.append("      set position of tBadge2 to {1585, 57}")

        # 3. Top-left mixed-color title (flattened single line so AppleScript char indexing matches)
        proj = re.sub(r"[\r\n]+", " ", str(spec.project_build or "PJx PxT"))
        m_title = re.sub(r"[\r\n]+", " ", str(spec.metric_title or "Metric"))
        full_title = f"{proj} | {m_title}"
        split_start = len(proj) + 1  # 1-based AppleScript character index of space before '|'
        parts.append(
            f'      set tTitle to make new text item with properties {{object text:{_as_quote(full_title)}}}'
        )
        parts.append('      set font of object text of tTitle to "Helvetica Neue"')
        parts.append("      set size of object text of tTitle to 48")
        parts.append(f"      set color of object text of tTitle to {c_blue_title}")
        if split_start <= len(full_title):
            parts.append("      try")
            parts.append(
                f"        set color of characters {split_start} through -1 of object text of tTitle to {c_gray_title}"
            )
            parts.append("      end try")
        parts.append("      set position of tTitle to {24, 24}")

        # 4. Upper-left Failure rate & Findings summary block (matched to reference baselines)
        for var_name, txt_val, font_name, col_rgb, y_pos in (
            ("tFrHdr", "Failure rate", "Helvetica-Bold", c_hdr_blue, 118),
            ("tFrVal", spec.failure_rate_line, "Helvetica", c_body_dark, 143),
            ("tFdHdr", "Findings", "Helvetica-Bold", c_hdr_blue, 190),
            ("tFdVal", spec.findings_text, "Helvetica", c_body_dark, 215),
        ):
            parts.append(
                f'      set {var_name} to make new text item with properties {{object text:{_as_quote(txt_val)}}}'
            )
            parts.append(f'      set font of object text of {var_name} to "{font_name}"')
            parts.append(f"      set size of object text of {var_name} to 20")
            parts.append(f"      set color of object text of {var_name} to {col_rgb}")
            parts.append(f"      set position of {var_name} to {{29, {y_pos}}}")

        # 5. Embedded PNGs (tabulate, multiline, boxplot)
        for key in ("tabulate", "multiline", "boxplot"):
            if key not in assets:
                continue
            fpath, x, y, w, h = assets[key]
            parts.append(
                f'      make new image with properties {{file:(POSIX file {_as_quote(fpath)}), position:{{{x}, {y}}}, width:{w}, height:{h}}}'
            )

        parts.append("    end tell")

    parts.append(f"    save doc in (POSIX file {_as_quote(output_key_path)})")
    parts.append("    close doc saving no")
    parts.append("  on error errMsg")
    parts.append("    try")
    parts.append("      close doc saving no")
    parts.append("    end try")
    parts.append("    error errMsg")
    parts.append("  end try")
    parts.append("end tell")
    return "\n".join(parts)


def export_keynote_deck(
    slide_specs: list[KeynoteSlideSpec],
    output_path: Path | str,
    *,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> Path:
    """Create and save a native macOS Keynote ``.key`` presentation via AppleScript."""
    if not is_keynote_available():
        raise RuntimeError("Keynote (.key) export requires macOS with /Applications/Keynote.app installed.")
    if not slide_specs:
        raise ValueError("No slides provided for Keynote export.")

    out_p = Path(output_path).expanduser().resolve()
    if out_p.suffix.lower() != ".key":
        out_p = out_p.with_suffix(".key")
    out_p.parent.mkdir(parents=True, exist_ok=True)

    if cancel_check and cancel_check():
        raise RuntimeError("Export cancelled")

    with tempfile.TemporaryDirectory(prefix="aco_keynote_") as tmpdir:
        tmp = Path(tmpdir)
        badge_bg_p = tmp / "badge_bg.png"
        divider_p = tmp / "divider.png"
        tmp_out = tmp / out_p.name
        # Crisp 2x assets for sharp Retina rendering
        Image.new("RGB", (634, 110), "#DEEBFC").save(badge_bg_p)
        Image.new("RGB", (3680, 4), "#B0B0B0").save(divider_p)

        # Target boxes on 1920x1080 canvas matching reference layout
        boxes = {
            "tabulate": (1185, 133, 710, 207),
            "multiline": (12, 467, 953, 595),
            "boxplot": (979, 467, 926, 595),
        }

        asset_paths: list[dict[str, tuple[str, int, int, int, int]]] = []
        for idx, spec in enumerate(slide_specs, 1):
            slide_assets: dict[str, tuple[str, int, int, int, int]] = {}
            for key, raw_png in (
                ("tabulate", spec.tabulate_png),
                ("multiline", spec.multiline_png),
                ("boxplot", spec.boxplot_png),
            ):
                if not raw_png:
                    continue
                img_p = tmp / f"s{idx}_{key}.png"
                img_p.write_bytes(raw_png)
                with Image.open(img_p) as im:
                    iw, ih = im.size
                bx, by, bw, bh = boxes[key]
                if key == "tabulate":
                    fx, fy, fw, fh = _fit_rect(iw, ih, bx, by, bw, bh)
                    # Align tabulate cleanly to top-right of its box
                    fx = bx + (bw - fw)
                    fy = by
                else:
                    fx, fy, fw, fh = _fit_rect(iw, ih, bx, by, bw, bh)
                    # Top-align charts cleanly to reference y=467
                    fy = by
                slide_assets[key] = (str(img_p), fx, fy, fw, fh)
            asset_paths.append(slide_assets)

        if cancel_check and cancel_check():
            raise RuntimeError("Export cancelled")

        script = _build_applescript(slide_specs, asset_paths, str(badge_bg_p), str(divider_p), str(tmp_out))
        if progress_cb:
            progress_cb(90, "Building Keynote (.key) presentation…")

        res = subprocess.run(
            ["osascript", "-"],
            input=script,
            text=True,
            capture_output=True,
            timeout=120,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError(f"Keynote AppleScript failed: {(res.stderr or res.stdout).strip()}")

        if not tmp_out.exists():
            raise RuntimeError(f"Keynote did not create expected file: {tmp_out}")

        if cancel_check and cancel_check():
            raise RuntimeError("Export cancelled")

        if out_p.exists():
            if out_p.is_dir():
                shutil.rmtree(out_p)
            else:
                out_p.unlink()
        shutil.move(str(tmp_out), str(out_p))

    if progress_cb:
        progress_cb(100, f"Saved {out_p.name}")
    return out_p
