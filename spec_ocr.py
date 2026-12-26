"""Spec Table Formula Evaluator, COS # Range Expander, and Spec-from-Image Parser."""
from __future__ import annotations

import ast
import difflib
import itertools
import operator
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}


def _eval_num_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_num_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp):
        v = _eval_num_node(node.operand)
        if isinstance(node.op, ast.UAdd):
            return +v
        if isinstance(node.op, ast.USub):
            return -v
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
        lval = _eval_num_node(node.left)
        rval = _eval_num_node(node.right)
        if isinstance(node.op, ast.Div) and abs(rval) < 1e-15:
            raise ZeroDivisionError("Division by zero in spec formula")
        if isinstance(node.op, ast.Pow) and abs(rval) > 100:
            raise ValueError("Exponent too large in spec formula")
        return float(_SAFE_OPS[type(node.op)](lval, rval))
    raise ValueError("Unsupported formula syntax")


def evaluate_spec_formula(text: str) -> float | None:
    """Evaluate a spec cell string (plain float or '=0.56+0.44' arithmetic formula)."""
    raw = str(text or "").strip()
    if not raw:
        return None
    if raw.startswith("="):
        expr = raw[1:].strip()
    else:
        try:
            return float(raw)
        except ValueError:
            expr = raw
    if not expr:
        return None
    try:
        tree = ast.parse(expr, mode="eval")
        val = _eval_num_node(tree)
        return round(val, 6)
    except Exception:
        return None


_COS_PREFIX_MAP = str.maketrans({"I": "1", "L": "1", "|": "1", "O": "0", "Q": "0"})
_COS_SUFFIX_CONFUSIONS: dict[str, tuple[str, ...]] = {
    "8": ("B",),
    "0": ("U", "D", "O", "Q"),
    "6": ("G",),
    "5": ("S",),
    "1": ("I", "L"),
    "2": ("Z",),
    "4": ("A",),
}
_COS_TOKEN_RE = r"[0-9IL|OQ]{1,2}[A-Z0-9]{1,3}"
_COS_RANGE_RE = re.compile(rf"(?<![A-Z0-9|])({_COS_TOKEN_RE})\s*[-–—]\s*({_COS_TOKEN_RE})(?![A-Z0-9])")
_COS_SINGLE_RE = re.compile(rf"(?<![A-Z0-9|])({_COS_TOKEN_RE})(?![A-Z0-9])")
_FLOAT_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")


def normalize_cos_code(
    code: str,
    known_codes: Sequence[str] | None = None,
    *,
    expected_prefix: str | None = None,
    after_code: str | None = None,
) -> str:
    """Normalize CAD-font COS # misreads (e.g. '1IAA' -> '11AA', 'ICG' -> '11CG', '1180' -> '11BU')."""
    raw = re.sub(r"[^A-Z0-9|]", "", str(code or "").upper())
    if len(raw) < 3:
        return raw

    known_upper = {str(k).upper(): str(k) for k in known_codes} if known_codes else {}

    # 1. Fused 1-stroke leading prefix like 'ICG', '1CG', '|CG' when row has 2-digit prefix '11'
    m_fused = re.match(r"^([0-9IL|OQ])([A-Z]{2})$", raw)
    if m_fused:
        lead_ch = m_fused.group(1).translate(_COS_PREFIX_MAP)
        tail = m_fused.group(2)
        if known_upper:
            if expected_prefix and f"{expected_prefix}{tail}" in known_upper:
                return known_upper[f"{expected_prefix}{tail}"]
            matches = [orig for ku, orig in known_upper.items() if ku.endswith(tail) and ku[:1] == lead_ch]
            if len(matches) == 1:
                return matches[0]
        if expected_prefix and len(expected_prefix) == 2 and lead_ch in expected_prefix:
            return expected_prefix + tail

    # 2. First 2 chars of cosmetic point codes like 11AA, 10AB, 12A are digits
    m_two = re.match(r"^([0-9IL|OQ]{2})([A-Z0-9]{1,3})$", raw)
    if m_two:
        prefix = m_two.group(1).translate(_COS_PREFIX_MAP)
        suffix = m_two.group(2)
        if any(ch.isdigit() for ch in suffix):
            char_opts = [_COS_SUFFIX_CONFUSIONS.get(ch, (ch,)) for ch in suffix]
            expanded_cands = [prefix + "".join(comb) for comb in itertools.product(*char_opts)]
            if known_upper:
                hit_cands = [c for c in expanded_cands if c in known_upper]
                if hit_cands:
                    if after_code:
                        after_up = after_code.upper()
                        gt_hits = [c for c in hit_cands if c > after_up]
                        if gt_hits:
                            return known_upper[gt_hits[0]]
                    return known_upper[hit_cands[0]]
            if after_code:
                after_up = after_code.upper()
                gt_cands = [c for c in expanded_cands if c > after_up]
                if gt_cands:
                    return gt_cands[0]
            cand = expanded_cands[0]
        else:
            cand = prefix + suffix
    else:
        cand = raw

    if known_upper:
        if cand in known_upper:
            return known_upper[cand]
        close = difflib.get_close_matches(cand, list(known_upper.keys()), n=1, cutoff=0.72)
        if close:
            return known_upper[close[0]]
    return cand


def expand_cos_codes(
    text: str,
    known_codes: Sequence[str] | None = None,
) -> list[tuple[str, str]]:
    """Parse engineering COS # ranges like '11AA-11AC, 11DE-11DG' or '11BA-11BM; 11BU -11CG'."""
    cleaned = str(text or "").upper().replace(";", ",").replace(":", ",")
    # Only collapse whitespace-delimited cell separators ' | ', NEVER strip leading '|' inside '|1BU'
    cleaned = re.sub(r"\s+\|\s+", " ", cleaned)
    cleaned = re.sub(r"\s*[-–—]\s*", "-", cleaned)

    # Detect dominant 2-digit prefix in this row (e.g. '11' from '11BA-11BM')
    prefix_counts: dict[str, int] = {}
    for mp in re.finditer(r"(?<![A-Z0-9])(\d{2})[A-Z]{1,3}(?![A-Z0-9])", cleaned):
        pf = mp.group(1)
        prefix_counts[pf] = prefix_counts.get(pf, 0) + 1
    expected_prefix = max(prefix_counts, key=prefix_counts.get) if prefix_counts else None

    pairs: list[tuple[str, str]] = []
    consumed_spans: list[tuple[int, int]] = []
    prev_end: str | None = None
    for m in _COS_RANGE_RE.finditer(cleaned):
        s_code = normalize_cos_code(m.group(1), known_codes, expected_prefix=expected_prefix, after_code=prev_end)
        e_code = normalize_cos_code(m.group(2), known_codes, expected_prefix=expected_prefix, after_code=s_code)
        if re.match(r"^\d{1,2}[A-Z]{1,3}$", s_code) and re.match(r"^\d{1,2}[A-Z]{1,3}$", e_code):
            pairs.append((s_code, e_code))
            consumed_spans.append(m.span())
            prev_end = e_code

    for m in _COS_SINGLE_RE.finditer(cleaned):
        s, e = m.span()
        if any(cs <= s and e <= ce for cs, ce in consumed_spans):
            continue
        code = normalize_cos_code(m.group(1), known_codes, expected_prefix=expected_prefix, after_code=prev_end)
        if re.match(r"^\d{1,2}[A-Z]{1,3}$", code):
            pairs.append((code, code))
            prev_end = code
    return pairs


def reconstruct_table_lines_from_boxes(raw_lines: list[str], y_tol: float = 0.022) -> str:
    """Cluster Vision 'y_mid\\tx_min\\ttext' observations into table rows anchored by numeric cells."""
    obs: list[tuple[float, float, str]] = []
    for ln in raw_lines:
        parts = ln.split("\t", 2)
        if len(parts) == 3:
            try:
                ym = float(parts[0])
                xm = float(parts[1])
                txt = parts[2].strip()
                if txt:
                    obs.append((ym, xm, txt))
                continue
            except ValueError:
                pass
        if ln.strip():
            obs.append((-1.0, 0.0, ln.strip()))

    if not obs or all(o[0] < 0 for o in obs):
        return "\n".join(o[2] for o in obs)

    # Identify right-hand numeric cells (Nominal, +TOL, -TOL) as row anchors
    num_obs = [o for o in obs if o[1] >= 0.45 and _FLOAT_RE.match(o[2].replace(" ", ""))]
    if len(num_obs) >= 3:
        num_obs.sort(key=lambda t: (t[0], t[1]))
        anchor_bands: list[list[tuple[float, float, str]]] = []
        for item in num_obs:
            if not anchor_bands:
                anchor_bands.append([item])
                continue
            band_y = sum(x[0] for x in anchor_bands[-1]) / len(anchor_bands[-1])
            if abs(item[0] - band_y) <= y_tol:
                anchor_bands[-1].append(item)
            else:
                anchor_bands.append([item])

        anchor_ys = [sum(x[0] for x in b) / len(b) for b in anchor_bands]
        buckets: list[list[tuple[float, float, str]]] = [[] for _ in anchor_ys]
        for item in obs:
            best_i = min(range(len(anchor_ys)), key=lambda i: abs(item[0] - anchor_ys[i]))
            buckets[best_i].append(item)

        out_lines: list[str] = []
        for b in buckets:
            if not b:
                continue
            # Sort left-to-right by x_min, then top-to-bottom within wrapped multi-line cells
            b.sort(key=lambda t: (round(t[1], 1), t[0]))
            out_lines.append(" | ".join(t[2] for t in b))
        return "\n".join(out_lines)

    # Fallback: cluster solely by y_mid
    obs.sort(key=lambda t: (t[0], t[1]))
    rows: list[list[tuple[float, float, str]]] = []
    for item in obs:
        if not rows:
            rows.append([item])
            continue
        row_y = sum(x[0] for x in rows[-1]) / len(rows[-1])
        if abs(item[0] - row_y) <= y_tol:
            rows[-1].append(item)
        else:
            rows.append([item])

    out_lines = []
    for row in rows:
        row.sort(key=lambda t: t[1])
        out_lines.append(" | ".join(t[2] for t in row))
    return "\n".join(out_lines)


def _compute_bounds_from_triplet(
    c3: float, c4: float, c5: float, layout: str
) -> tuple[float, float, float]:
    """Return (usl, target, lsl) from 3 numeric columns according to layout."""
    if layout == "minus_nom_plus":
        nom = c4
        lsl = round(nom - abs(c3), 6)
        usl = round(nom + abs(c5), 6)
        return usl, nom, lsl
    # nom_plus_minus (Ảnh 1: Col 3 = Nominal, Col 4 = +TOL, Col 5 = -TOL)
    nom = c3
    usl = round(nom + abs(c4), 6)
    lsl = round(nom - abs(c5), 6)
    return usl, nom, lsl


def parse_spec_table_text(
    raw_text: str,
    *,
    column_layout: str = "nom_plus_minus",
    known_codes: Sequence[str] | None = None,
) -> list[dict[str, str]]:
    """Parse pasted or image-extracted spec table text into Multi-Spec rows.

    Default layout (``"nom_plus_minus"``):
      - Col 2: Start Point – End Point (``COS #``)
      - Col 3: ``Nominal`` -> ``Target``
      - Col 4: ``+TOL`` -> ``USL = Col3 + Col4``
      - Col 5: ``-TOL`` -> ``LSL = Col3 - Col5``
    """
    lines = [ln.strip() for ln in str(raw_text or "").splitlines() if ln.strip()]
    rows: list[dict[str, str]] = []

    detected_layout = column_layout
    if detected_layout == "auto":
        joined_upper = " ".join(lines[:4]).upper()
        if "+TOL" in joined_upper and "-TOL" in joined_upper and "NOMINAL" in joined_upper:
            idx_nom = joined_upper.find("NOMINAL")
            idx_plus = joined_upper.find("+TOL")
            idx_minus = joined_upper.find("-TOL")
            if idx_minus < idx_nom < idx_plus:
                detected_layout = "minus_nom_plus"
            else:
                detected_layout = "nom_plus_minus"
        else:
            detected_layout = "nom_plus_minus"

    num_triplet_re = re.compile(
        r"([+-]?\d+(?:\.\d+)?)\s*(?:\|\s*|\s+)([+-]?\d+(?:\.\d+)?)\s*(?:\|\s*|\s+)([+-]?\d+(?:\.\d+)?)\s*$"
    )

    buf = ""
    for ln in lines:
        upper = ln.upper()
        if any(hdr in upper for hdr in ("DESCRIPTION", "NOMINAL", "+TOL", "-TOL", "COS #")):
            continue
        buf = f"{buf} {ln}".strip() if buf else ln
        m = num_triplet_re.search(buf)
        if not m:
            continue

        c3 = float(m.group(1))
        c4 = float(m.group(2))
        c5 = float(m.group(3))

        usl, nom, lsl = _compute_bounds_from_triplet(c3, c4, c5, detected_layout)

        prefix = buf[: m.start()].strip()
        pairs = expand_cos_codes(prefix, known_codes=known_codes)
        if not pairs:
            pairs = [("", "")]
        for start_pt, end_pt in pairs:
            rows.append(
                {
                    "Start Point": start_pt,
                    "End Point": end_pt,
                    "USL": f"{usl:g}",
                    "Target": f"{nom:g}",
                    "LSL": f"{lsl:g}",
                }
            )
        buf = ""
    return rows


def expand_spec_rows_to_dict(
    rows: list[dict[str, str]],
    ordered_labels: Sequence[str] | None = None,
) -> dict[str, dict[str, float | None]]:
    """Expand parsed (Start Point, End Point, USL, Target, LSL) rows into per-point spec dict."""
    labels = [str(l) for l in (ordered_labels or [])]
    label_upper_to_orig = {l.upper(): l for l in labels}
    out: dict[str, dict[str, float | None]] = {}

    for rec in rows:
        sp = str(rec.get("Start Point", "")).strip().upper()
        ep = str(rec.get("End Point", "")).strip().upper() or sp
        usl = evaluate_spec_formula(rec.get("USL", ""))
        tgt = evaluate_spec_formula(rec.get("Target", ""))
        lsl = evaluate_spec_formula(rec.get("LSL", ""))
        if usl is None and tgt is None and lsl is None:
            continue
        spec_entry: dict[str, float | None] = {"LSL": lsl, "Target": tgt, "USL": usl}
        if not sp:
            continue

        if labels and sp in label_upper_to_orig and ep in label_upper_to_orig:
            i0 = labels.index(label_upper_to_orig[sp])
            i1 = labels.index(label_upper_to_orig[ep])
            lo, hi = (i0, i1) if i0 <= i1 else (i1, i0)
            for lbl in labels[lo : hi + 1]:
                out[lbl] = dict(spec_entry)
        elif labels:
            # Fallback lexicographic range match strictly within the SAME numeric prefix (e.g. 11AA <= x <= 11AC)
            m_sp = re.match(r"^(\d+)([A-Z]+)$", sp)
            m_ep = re.match(r"^(\d+)([A-Z]+)$", ep)
            if m_sp and m_ep and m_sp.group(1) == m_ep.group(1):
                pref = m_sp.group(1)
                a_lo, a_hi = sorted((m_sp.group(2), m_ep.group(2)))
                for lbl in labels:
                    m_l = re.match(r"^(\d+)([A-Z]+)$", lbl.upper())
                    if m_l and m_l.group(1) == pref and a_lo <= m_l.group(2) <= a_hi:
                        out[lbl] = dict(spec_entry)
            else:
                lo_s, hi_s = sorted((sp, ep))
                for lbl in labels:
                    lu = lbl.upper()
                    if lo_s <= lu <= hi_s and len(lu) == len(lo_s):
                        out[lbl] = dict(spec_entry)
        else:
            out[sp] = dict(spec_entry)
            if ep != sp:
                out[ep] = dict(spec_entry)
    return out


def _upscale_image_for_recognition(image_path: Path) -> Path | None:
    """Upscale spec table image up to 4x via halo-free Lanczos for crisp 1px CAD-font recognition."""
    try:
        from PIL import Image

        with Image.open(image_path) as im:
            gray = im.convert("L")
            w, h = gray.size
            scale = min(4.0, 5200.0 / max(1, w, h))
            if scale < 1.0:
                scale = 1.0
            up = gray.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)
            fd, tmp_name = tempfile.mkstemp(suffix=".png")
            os.close(fd)
            up.save(tmp_name, format="PNG")
            return Path(tmp_name)
    except Exception:
        return None


def ocr_image_to_text(image_path: str) -> str:
    """Extract table-ordered text from a spec image offline using macOS Apple Vision or Tesseract."""
    p = Path(image_path)
    if not p.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")

    tmp_img = _upscale_image_for_recognition(p)
    target_path = tmp_img if tmp_img is not None else p
    try:
        if sys.platform == "darwin" and Path("/usr/bin/swift").exists():
            swift_code = r'''
import Foundation
import Vision
import AppKit

let args = CommandLine.arguments
guard args.count > 1 else { exit(1) }
let url = URL(fileURLWithPath: args[1])
guard let img = NSImage(contentsOf: url),
      let tiff = img.tiffRepresentation,
      let rep = NSBitmapImageRep(data: tiff),
      let cgImg = rep.cgImage else {
    fputs("Failed to load image\n", stderr)
    exit(2)
}
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.usesLanguageCorrection = false
let handler = VNImageRequestHandler(cgImage: cgImg, options: [:])
try handler.perform([req])
for obs in (req.results ?? []) {
    if let best = obs.topCandidates(1).first {
        let box = obs.boundingBox
        let yMid = 1.0 - (box.origin.y + box.size.height / 2.0)
        let xMin = box.origin.x
        print(String(format: "%.5f\t%.5f\t%@", yMid, xMin, best.string))
    }
}
'''
            proc = subprocess.run(
                ["/usr/bin/swift", "-e", swift_code, str(target_path)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return reconstruct_table_lines_from_boxes(proc.stdout.splitlines())

        tess = shutil.which("tesseract")
        if tess:
            proc = subprocess.run([tess, str(target_path), "stdout", "--psm", "6"], capture_output=True, text=True, timeout=30)
            if proc.returncode == 0:
                return proc.stdout

        if sys.platform == "win32" and shutil.which("powershell"):
            ps_script = (
                "$ErrorActionPreference='Stop';"
                "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
                "[void][Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime];"
                "[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime];"
                "[void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime];"
                "$f=[Windows.Storage.StorageFile]::GetFileFromPathAsync($env:OCR_IMG_PATH).GetAwaiter().GetResult();"
                "$s=$f.OpenAsync([Windows.Storage.FileAccessMode]::Read).GetAwaiter().GetResult();"
                "$d=[Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s).GetAwaiter().GetResult();"
                "$b=$d.GetSoftwareBitmapAsync().GetAwaiter().GetResult();"
                "$e=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages();"
                "$r=$e.RecognizeAsync($b).GetAwaiter().GetResult();"
                "$r.Lines | ForEach-Object { $_.Text }"
            )
            env = {**os.environ, "OCR_IMG_PATH": str(target_path.resolve())}
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=30,
                env=env,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout

        raise RuntimeError("No offline image text reader available.")
    finally:
        if tmp_img is not None and tmp_img.exists():
            try:
                tmp_img.unlink()
            except OSError:
                pass


from i18n import tr
from ui_shared import get_current_language, get_language_bus


class SpecOCRDialog(QDialog):
    """Interactive dialog to import a Spec image or paste spec text and edit/apply rows."""

    COLS = ["Start Point", "End Point", "USL", "Target", "LSL"]

    def __init__(
        self,
        parent: QWidget | None = None,
        known_codes: Sequence[str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._known_codes = list(known_codes) if known_codes else None
        self._lang = get_current_language()
        self.setWindowTitle(tr("ocr_title", self._lang))
        self.resize(860, 560)
        self.parsed_rows: list[dict[str, str]] = []
        self._build_ui()
        get_language_bus().languageChanged.connect(self._apply_language)
        self.destroyed.connect(self._disconnect_lang)

    def _disconnect_lang(self, *_args) -> None:
        try:
            get_language_bus().languageChanged.disconnect(self._apply_language)
        except Exception:
            pass

    def _apply_language(self, lang: str | None = None) -> None:
        if lang:
            self._lang = str(lang)
        self.setWindowTitle(tr("ocr_title", self._lang))
        if hasattr(self, "_btn_img"):
            self._btn_img.setText(tr("ocr_btn_load", self._lang))
            self._btn_parse.setText(tr("ocr_btn_parse", self._lang))
            self._lbl_order.setText(tr("ocr_lbl_order", self._lang))
            self.cb_layout.setItemText(0, tr("ocr_lay_default", self._lang))
            self.cb_layout.setItemText(1, tr("ocr_lay_minus", self._lang))
            self.cb_layout.setItemText(2, tr("ocr_lay_auto", self._lang))
            self._hint.setText(tr("ocr_hint", self._lang))
            self.txt_raw.setPlaceholderText(tr("ocr_raw_ph", self._lang))
            if hasattr(self, "tbl"):
                self.tbl.setHorizontalHeaderLabels([
                    tr("ocr_col_start", self._lang),
                    tr("ocr_col_end", self._lang),
                    "USL",
                    "Target",
                    "LSL",
                ])
            if (b := self._bb.button(QDialogButtonBox.StandardButton.Ok)) is not None:
                b.setText(tr("btn_ok", self._lang))
            if (b := self._bb.button(QDialogButtonBox.StandardButton.Cancel)) is not None:
                b.setText(tr("btn_cancel", self._lang))

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        btn_img = QPushButton(tr("ocr_btn_load", self._lang))
        self._btn_img = btn_img
        btn_img.clicked.connect(self._on_load_image)
        btn_parse = QPushButton(tr("ocr_btn_parse", self._lang))
        self._btn_parse = btn_parse
        btn_parse.clicked.connect(self._on_parse_text)

        self.cb_layout = QComboBox()
        self.cb_layout.addItem(tr("ocr_lay_default", self._lang), "nom_plus_minus")
        self.cb_layout.addItem(tr("ocr_lay_minus", self._lang), "minus_nom_plus")
        self.cb_layout.addItem(tr("ocr_lay_auto", self._lang), "auto")
        self.cb_layout.currentIndexChanged.connect(self._on_parse_text)

        top.addWidget(btn_img)
        top.addWidget(btn_parse)
        self._lbl_order = QLabel(tr("ocr_lbl_order", self._lang))
        top.addWidget(self._lbl_order)
        top.addWidget(self.cb_layout, 1)
        lay.addLayout(top)

        hint = QLabel(tr("ocr_hint", self._lang))
        self._hint = hint
        hint.setWordWrap(True)
        lay.addWidget(hint)

        split = QSplitter(Qt.Orientation.Vertical)
        self.txt_raw = QPlainTextEdit()
        self.txt_raw.setPlaceholderText(tr("ocr_raw_ph", self._lang))
        split.addWidget(self.txt_raw)

        self.tbl = QTableWidget(0, 5)
        self.tbl.setHorizontalHeaderLabels([
            tr("ocr_col_start", self._lang),
            tr("ocr_col_end", self._lang),
            "USL",
            "Target",
            "LSL",
        ])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        split.addWidget(self.tbl)
        lay.addWidget(split, 1)

        sc_paste = QShortcut(QKeySequence.StandardKey.Paste, self.tbl)
        sc_paste.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_paste.activated.connect(self._paste_cells)
        sc_copy = QShortcut(QKeySequence.StandardKey.Copy, self.tbl)
        sc_copy.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_copy.activated.connect(self._copy_cells)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._bb = bb
        if (b := bb.button(QDialogButtonBox.StandardButton.Ok)) is not None:
            b.setText(tr("btn_ok", self._lang))
        if (b := bb.button(QDialogButtonBox.StandardButton.Cancel)) is not None:
            b.setText(tr("btn_cancel", self._lang))
        bb.accepted.connect(self._on_accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _on_load_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Spec Image", "", "Images (*.png *.jpg *.jpeg *.bmp *.tiff *.webp)"
        )
        if not path:
            return
        try:
            text = ocr_image_to_text(path)
            self.txt_raw.setPlainText(text)
            self._on_parse_text()
        except Exception as exc:
            QMessageBox.warning(self, "Spec from Image Error", str(exc))

    def _on_parse_text(self) -> None:
        layout = str(self.cb_layout.currentData() or "nom_plus_minus")
        rows = parse_spec_table_text(
            self.txt_raw.toPlainText(),
            column_layout=layout,
            known_codes=self._known_codes,
        )
        self.tbl.setRowCount(len(rows))
        for r, rec in enumerate(rows):
            for c, cname in enumerate(self.COLS):
                self.tbl.setItem(r, c, QTableWidgetItem(rec.get(cname, "")))

    def _copy_cells(self) -> None:
        ranges = self.tbl.selectedRanges()
        if not ranges:
            return
        rng = ranges[0]
        lines = []
        for r in range(rng.topRow(), rng.bottomRow() + 1):
            vals = [self.tbl.item(r, c).text() if self.tbl.item(r, c) else "" for c in range(rng.leftColumn(), rng.rightColumn() + 1)]
            lines.append("\t".join(vals))
        QApplication.clipboard().setText("\n".join(lines))

    def _paste_cells(self) -> None:
        text = QApplication.clipboard().text()
        if not text:
            return
        r0 = max(0, self.tbl.currentRow())
        c0 = max(0, self.tbl.currentColumn())
        lines = [ln.split("\t") for ln in text.splitlines() if ln != ""]
        if r0 + len(lines) > self.tbl.rowCount():
            self.tbl.setRowCount(r0 + len(lines))
        for dr, cols in enumerate(lines):
            for dc, val in enumerate(cols):
                if c0 + dc < 5:
                    self.tbl.setItem(r0 + dr, c0 + dc, QTableWidgetItem(val.strip()))

    def _on_accept(self) -> None:
        out: list[dict[str, str]] = []
        for r in range(self.tbl.rowCount()):
            rec: dict[str, str] = {}
            for c, cname in enumerate(self.COLS):
                txt = self.tbl.item(r, c).text().strip() if self.tbl.item(r, c) else ""
                if cname in ("USL", "Target", "LSL") and txt:
                    val = evaluate_spec_formula(txt)
                    txt = f"{val:g}" if val is not None else txt
                rec[cname] = txt
            if any(rec.values()):
                out.append(rec)
        self.parsed_rows = out
        self.accept()
