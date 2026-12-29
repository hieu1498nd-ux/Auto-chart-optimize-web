"""Build the single-file offline HTML/WASM Web Edition (`docs/index.html` & `dist/auto_chart_tool.html`).

Compiles `aco-wasm` for `wasm32-unknown-unknown`, base64-inlines the `.wasm` binary,
concatenates modular JMP 17/18 Pro CSS + JS + EN/VI/ZH translations in exact
deterministic order, asserts zero external CDN dependencies, and enforces <= 3.0 MB.
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from i18n import TRANSLATIONS  # noqa: E402

CSS_FILES = [
    "css/tokens.css",
    "css/jmp_chrome.css",
    "css/components.css",
]

JS_FILES = [
    "js/icons.js",
    "js/state.js",
    "js/modal.js",
    "js/spec_layout.js",
    "js/axis_dialog.js",
    "js/local_filter.js",
    "js/renderer_2d.js",
    "js/stack_dialog.js",
    "js/spec_dialog.js",
    "js/launcher.js",
    "js/datatable.js",
    "js/export_bench.js",
    "js/graph_builder.js",
    "js/tabulate.js",
    "js/quick_graph.js",
    "js/quick_report.js",
    "js/cpk_window.js",
    "js/fa_window.js",
    "js/flatness_window.js",
    "js/topsub_window.js",
    "js/shell.js",
]

MAX_HTML_BYTES = 3 * 1024 * 1024  # 3.0 MB strict offline ceiling

WEB_I18N: dict[str, dict[str, str]] = {
    # Header & Navigation
    "web_title": {
        "en": "Auto Charting Tool",
        "vi": "Auto Charting Tool",
        "zh": "Auto Charting Tool",
    },
    "web_open_file": {
        "en": "Open File…",
        "vi": "Mở file…",
        "zh": "打开文件…",
    },
    "web_demo_50k": {
        "en": "Demo 50k",
        "vi": "Mẫu 50k",
        "zh": "演示 50k",
    },
    "web_demo_200k": {
        "en": "Demo 200k",
        "vi": "Mẫu 200k",
        "zh": "演示 200k",
    },
    "web_guide": {
        "en": "Guide",
        "vi": "Hướng dẫn",
        "zh": "向导",
    },
    "btn_light": {"en": "Light", "vi": "Sáng", "zh": "浅色"},
    "btn_dark": {"en": "Dark", "vi": "Tối", "zh": "深色"},
    "btn_cancel": {"en": "Cancel", "vi": "Hủy", "zh": "取消"},
    "btn_close": {"en": "Close", "vi": "Đóng", "zh": "关闭"},
    "btn_ok": {"en": "OK", "vi": "OK", "zh": "确定"},
    "btn_apply": {"en": "Apply", "vi": "Áp dụng", "zh": "应用"},
    "btn_clear": {"en": "Clear", "vi": "Xóa", "zh": "清除"},
    "btn_reset": {"en": "Reset", "vi": "Đặt lại", "zh": "重置"},
    "btn_add": {"en": "Add", "vi": "Thêm", "zh": "添加"},
    "status_ready": {"en": "Ready", "vi": "Sẵn sàng", "zh": "就绪"},
    "opt_no_table": {"en": "(No table)", "vi": "(Chưa có bảng)", "zh": "(无数据表)"},
    "opt_auto_none": {"en": "(Select…)", "vi": "(Chọn…)", "zh": "(请选择…)"},
    "web_tab_home": {"en": "Home", "vi": "Trang chủ", "zh": "主页"},
    "web_tab_data": {"en": "Data Table", "vi": "Bảng dữ liệu", "zh": "数据表"},
    "web_tab_graph": {"en": "Graph Builder", "vi": "Graph Builder", "zh": "图形生成器"},
    "web_tab_tabulate": {"en": "Tabulate", "vi": "Tổng hợp", "zh": "制表汇总"},
    "web_tab_qg": {"en": "Quick", "vi": "Nhanh", "zh": "快捷图"},
    "web_tab_report": {"en": "Report", "vi": "Báo cáo", "zh": "报告"},
    "web_tab_cpk": {"en": "CPK", "vi": "CPK", "zh": "CPK"},
    "web_tab_fa": {"en": "Swap Test", "vi": "Đổi LK", "zh": "互换"},
    "web_tab_flat": {"en": "Flatness", "vi": "Độ phẳng", "zh": "平面度"},
    "web_tab_ts": {"en": "TopSub", "vi": "TopSub", "zh": "TopSub"},
    "web_tab_export": {"en": "Export", "vi": "Xuất", "zh": "导出"},
    "lnc_go_qg": {"en": "Quick Graph", "vi": "Biểu đồ nhanh", "zh": "快捷图表"},
    "lnc_go_rpt": {"en": "Summary Report", "vi": "Báo cáo tổng hợp", "zh": "汇总报告"},
    # Launcher
    "lnc_open_raw": {
        "en": "Open Measurements…",
        "vi": "Mở dữ liệu đo…",
        "zh": "打开测量数据…",
    },
    "lnc_open_ml": {
        "en": "Open Mapping List…",
        "vi": "Mở Mapping List…",
        "zh": "打开映射表…",
    },
    "lnc_open_bm": {
        "en": "Open Build Matrix…",
        "vi": "Mở Build Matrix…",
        "zh": "打开 Build Matrix…",
    },
    "lnc_preview_btn": {"en": "Preview…", "vi": "Xem trước…", "zh": "预览…"},
    "lnc_raw_none": {
        "en": "Measurement: not loaded",
        "vi": "Dữ liệu đo: chưa tải",
        "zh": "测量数据：未加载",
    },
    "lnc_ml_none": {
        "en": "Mapping List: optional",
        "vi": "Mapping List: tùy chọn",
        "zh": "映射表：可选",
    },
    "lnc_bm_none": {
        "en": "Build Matrix: optional",
        "vi": "Build Matrix: tùy chọn",
        "zh": "Build Matrix：可选",
    },
    "lnc_sec_files": {
        "en": "1. Import Files & Batch Sheets",
        "vi": "1. Nhập file & nhiều Sheet",
        "zh": "1. 导入文件与多工作表",
    },
    "lnc_loaded_list": {
        "en": "Loaded Datasets (independent specs per sheet)",
        "vi": "Các bộ dữ liệu đã tải (Spec độc lập từng sheet)",
        "zh": "已加载数据集（各工作表规格独立）",
    },
    "lnc_no_datasets": {
        "en": "No datasets loaded yet.",
        "vi": "Chưa có bộ dữ liệu nào.",
        "zh": "尚未加载数据集。",
    },
    "lnc_sec_clean": {
        "en": "2. Pre-Mapping Error Cleaning",
        "vi": "2. Lọc lỗi trước khi ghép",
        "zh": "2. 映射前异常值清洗",
    },
    "lnc_auto_clean": {
        "en": "Auto-scrub error & sentinel values on load",
        "vi": "Tự động lọc giá trị lỗi & mã sentinel khi tải",
        "zh": "加载时自动清洗错误值与哨兵值",
    },
    "lnc_extra_sent": {
        "en": "Extra sentinels",
        "vi": "Sentinel bổ sung",
        "zh": "自定义哨兵值",
    },
    "lnc_cleaned": {"en": "Cleaned", "vi": "Đã lọc", "zh": "已清洗"},
    "lnc_sec_ml": {
        "en": "3. Unit Mapping List",
        "vi": "3. Danh sách ghép đơn vị (Mapping)",
        "zh": "3. 序列号映射表",
    },
    "lnc_raw_key": {"en": "Raw SN Key", "vi": "Khóa SN (Raw)", "zh": "原始 SN 列"},
    "lnc_ml_key": {"en": "Mapping SN Key", "vi": "Khóa SN (ML)", "zh": "映射 SN 列"},
    "lnc_fuzzy": {"en": "Matching Mode", "vi": "Chế độ ghép", "zh": "匹配模式"},
    "lnc_fuzzy_chk": {"en": "Exact + Fuzzy SN", "vi": "Chính xác + Gần đúng", "zh": "精确 + 模糊匹配"},
    "lnc_dup_mode": {"en": "Duplicate SN", "vi": "Xử lý trùng SN", "zh": "重复 SN 处理"},
    "lnc_vendor_filter": {
        "en": "Smart *vendor* filter",
        "vi": "Lọc thông minh *vendor*",
        "zh": "智能 *vendor* 筛选",
    },
    "lnc_auto_map_btn": {
        "en": "Auto-Map Units",
        "vi": "Tự động ghép SN",
        "zh": "自动映射单位",
    },
    "lnc_ml_hint": {
        "en": "Load a Mapping List workbook to preview matching columns.",
        "vi": "Tải file Mapping List để xem trước các cột phù hợp.",
        "zh": "加载映射表以预览可合并列。",
    },
    "lnc_ml_no_cols": {
        "en": "No columns match filter.",
        "vi": "Không có cột khớp bộ lọc.",
        "zh": "无匹配列。",
    },
    "lnc_sec_bm": {
        "en": "4. 2-Part Build Matrix",
        "vi": "4. Build Matrix 2 phần",
        "zh": "4. 两段式 Build Matrix",
    },
    "lnc_bm_sheet": {"en": "BM Sheet", "vi": "Sheet BM", "zh": "BM 工作表"},
    "lnc_bm_mode": {"en": "BM Mode", "vi": "Chế độ BM", "zh": "BM 模式"},
    "lnc_bm_cfg_col": {"en": "Config Column", "vi": "Cột Config", "zh": "Config 列"},
    "lnc_bm_empty": {
        "en": "Load a 2-Part Build Matrix (.xlsx) with merged cells to detect Table 1 & Table 2.",
        "vi": "Tải Build Matrix (.xlsx) có ô gộp để nhận diện Bảng 1 & Bảng 2.",
        "zh": "加载含合并单元格的 Build Matrix (.xlsx) 以识别表 1 和表 2。",
    },
    "lnc_map_bm_btn": {
        "en": "Map Build Matrix",
        "vi": "Ghép Build Matrix",
        "zh": "映射 Build Matrix",
    },
    "lnc_sec_launch": {
        "en": "5. Launch Workspace",
        "vi": "5. Mở không gian làm việc",
        "zh": "5. 打开工作区",
    },
    "lnc_go_dt": {
        "en": "Open JMP Data Table",
        "vi": "Mở Bảng dữ liệu JMP",
        "zh": "打开 JMP 数据表",
    },
    "lnc_go_gb": {
        "en": "Open Graph Builder",
        "vi": "Mở Graph Builder",
        "zh": "打开图形生成器",
    },
    "lnc_go_tab": {
        "en": "Open Tabulate",
        "vi": "Mở Tabulate",
        "zh": "打开制表汇总",
    },
    "lnc_go_xlsx": {
        "en": "Export Mapped Excel (.xlsx)",
        "vi": "Xuất Excel đã ghép (.xlsx)",
        "zh": "导出映射后 Excel (.xlsx)",
    },
    "lnc_sec_summary": {
        "en": "Dataset Overview & Spec Limits",
        "vi": "Tổng quan dữ liệu & Giới hạn Spec",
        "zh": "数据集概览与规格限",
    },
    "lnc_empty_summary": {
        "en": "Load a measurement file (.xlsx/.csv) or click Demo 50k to inspect detected spec limits, column schema, and data quality.",
        "vi": "Tải file dữ liệu đo (.xlsx/.csv) hoặc nhấn Mẫu 50k để xem giới hạn spec, cấu trúc cột và chất lượng dữ liệu.",
        "zh": "加载测量文件 (.xlsx/.csv) 或点击演示 50k 查看规格限、列结构与数据质量。",
    },
    "lnc_specs_hdr": {
        "en": "Detected Specification Limits",
        "vi": "Giới hạn Spec đã nhận diện",
        "zh": "已识别规格限",
    },
    "lnc_cols_hdr": {"en": "Schema Preview", "vi": "Cấu trúc cột", "zh": "列结构预览"},
    "kv_rows": {"en": "Rows", "vi": "Số dòng", "zh": "行数"},
    "kv_cols": {"en": "Columns", "vi": "Số cột", "zh": "列数"},
    "kv_num_cat": {"en": "Num / Cat", "vi": "Số / Phân loại", "zh": "数值 / 分类"},
    "kv_specs": {"en": "Spec Limits", "vi": "Số Spec", "zh": "规格限数"},
    "kv_stack": {"en": "Stack Depth", "vi": "Độ sâu Stack", "zh": "堆叠层级"},
    # Welcome & Preview Modal
    "web_welcome_title": {
        "en": "Drop Excel (.xlsx/.xlsm/.xlsb/.xls) or CSV/TSV here",
        "vi": "Kéo thả file Excel (.xlsx/.xlsm/.xlsb/.xls) hoặc CSV/TSV vào đây",
        "zh": "拖放 Excel (.xlsx/.xlsm/.xlsb/.xls) 或 CSV/TSV 文件到此处",
    },
    "web_welcome_desc": {
        "en": "100% offline in your browser powered by Rust/WebAssembly. No Python, no server, no upload.",
        "vi": "Chạy 100% offline trên trình duyệt bằng Rust/WebAssembly. Không cần Python, không upload dữ liệu.",
        "zh": "基于 Rust/WebAssembly 浏览器 100% 离线运行。无需 Python、无需服务器、无需上传。",
    },
    "prev_title": {
        "en": "Excel Header Preview",
        "vi": "Xem trước dòng tiêu đề Excel",
        "zh": "Excel 表头预览",
    },
    "prev_sheet": {"en": "Sheet", "vi": "Sheet", "zh": "工作表"},
    "prev_header_row": {
        "en": "Header Row (1-based)",
        "vi": "Dòng tiêu đề (từ 1)",
        "zh": "表头行 (从 1 开始)",
    },
    "prev_click_hint": {
        "en": "Click any row in the 50×30 preview below to set it as the header row.",
        "vi": "Nhấp vào bất kỳ dòng nào trong bản xem trước 50×30 để chọn làm dòng tiêu đề.",
        "zh": "点击下方 50×30 预览中的任意行将其设为表头行。",
    },
    "prev_load_btn": {"en": "Load Sheet", "vi": "Tải Sheet", "zh": "加载工作表"},
    "prev_load_all": {"en": "Load All Sheets", "vi": "Tải tất cả Sheet", "zh": "加载全部工作表"},
    # Data Table
    "web_clean": {"en": "Clean", "vi": "Lọc lỗi", "zh": "清洗"},
    "web_dedup": {"en": "Dedup SN", "vi": "Lọc trùng SN", "zh": "SN 去重"},
    "web_stack": {"en": "Multi-Stack…", "vi": "Stack cột…", "zh": "堆叠列…"},
    "web_specs": {"en": "Spec Limits…", "vi": "Giới hạn Spec…", "zh": "规格限…"},
    "dt_formula": {"en": "Formula…", "vi": "Công thức…", "zh": "公式…"},
    "dt_transforms": {"en": "Transforms", "vi": "Biến đổi", "zh": "变换"},
    "dt_exclude": {"en": "Exclude", "vi": "Loại trừ", "zh": "排除"},
    "dt_hide": {"en": "Hide", "vi": "Ẩn", "zh": "隐藏"},
    "dt_label": {"en": "Label", "vi": "Gắn nhãn", "zh": "标记"},
    "dt_reset": {"en": "Reset", "vi": "Khôi phục", "zh": "重置"},
    "dt_split": {"en": "Split", "vi": "Chia đôi", "zh": "分屏"},
    "dt_info": {"en": "Table", "vi": "Bảng", "zh": "表信息"},
    "dt_cols": {"en": "Columns", "vi": "Cột", "zh": "列"},
    "dt_rows": {"en": "Rows", "vi": "Dòng", "zh": "行状态"},
    "dt_filter": {"en": "Filter:", "vi": "Lọc:", "zh": "筛选:"},
    "dt_all_cols": {"en": "All Columns", "vi": "Tất cả cột", "zh": "所有列"},
    "dt_fail_only": {"en": "Fail Only", "vi": "Chỉ dòng lỗi Spec", "zh": "仅超限行"},
    "dt_empty": {
        "en": "No table loaded yet.",
        "vi": "Chưa có bảng dữ liệu nào.",
        "zh": "尚未加载数据表。",
    },
    "web_export_csv": {"en": "Export CSV", "vi": "Xuất CSV", "zh": "导出 CSV"},
    "web_export_xlsx": {"en": "Export XLSX", "vi": "Xuất XLSX", "zh": "导出 XLSX"},
    # Stack Dialog
    "stk_title": {"en": "Stack Columns", "vi": "Stack cột (JMP)", "zh": "堆叠列 (JMP)"},
    "stk_hint": {
        "en": "Stack wide columns into long (Label, Data) format using zero-copy 1-hop views.",
        "vi": "Chuyển bảng ngang sang dạng dọc (Label, Data) bằng ánh xạ 1-hop không sao chép.",
        "zh": "使用零拷贝 1-hop 视图将宽表堆叠为 (Label, Data) 长表。",
    },
    "stk_depth_lbl": {"en": "Stack Depth", "vi": "Độ sâu Stack", "zh": "堆叠层级"},
    "stk_grp_select": {"en": "Select Columns", "vi": "Chọn cột", "zh": "选择列"},
    "stk_grp_target": {"en": "Stack Columns", "vi": "Cột cần Stack", "zh": "待堆叠列"},
    "stk_sel_all_num": {
        "en": "Select All Numeric",
        "vi": "Chọn tất cả cột số",
        "zh": "全选数值列",
    },
    "stk_search_cols": {"en": "Search columns…", "vi": "Tìm cột…", "zh": "搜索列…"},
    "stk_btn_add": {"en": "Stack →", "vi": "Thêm →", "zh": "添加 →"},
    "stk_btn_rem": {"en": "← Remove", "vi": "← Bỏ ra", "zh": "← 移除"},
    "stk_btn_clear": {"en": "Clear", "vi": "Xóa hết", "zh": "清空"},
    "stk_grp_out": {
        "en": "Output Table & Columns",
        "vi": "Tên bảng & cột đầu ra",
        "zh": "输出表与列名",
    },
    "stk_out_name": {"en": "Output name", "vi": "Tên bảng mới", "zh": "输出表名"},
    "stk_data_col": {"en": "Data column", "vi": "Cột dữ liệu", "zh": "数据列"},
    "stk_label_col": {"en": "Label column", "vi": "Cột nhãn", "zh": "标签列"},
    "stk_move_cols": {"en": "Move columns", "vi": "Vị trí cột mới", "zh": "新列位置"},
    "stk_to_last": {"en": "To Last", "vi": "Về cuối", "zh": "移至末尾"},
    "stk_to_first": {"en": "To First", "vi": "Lên đầu", "zh": "移至开头"},
    "stk_by_row": {"en": "Stack by row", "vi": "Stack theo dòng", "zh": "按行堆叠"},
    "stk_elim_missing": {
        "en": "Eliminate missing rows",
        "vi": "Bỏ dòng trống",
        "zh": "剔除缺失行",
    },
    "stk_grp_non": {
        "en": "Non-stacked columns",
        "vi": "Cột không Stack",
        "zh": "未堆叠列",
    },
    "stk_keep_all": {"en": "Keep All", "vi": "Giữ tất cả", "zh": "保留全部"},
    "stk_drop_all": {"en": "Drop All", "vi": "Bỏ tất cả", "zh": "全部丢弃"},
    "stk_keep_sel": {"en": "Select", "vi": "Chọn giữ", "zh": "选择保留"},
    "stk_cols_unit": {"en": "cols", "vi": "cột", "zh": "列"},
    "stk_rows_est": {"en": "rows", "vi": "dòng", "zh": "行"},
    "stk_new_cols": {"en": "New columns", "vi": "Cột mới", "zh": "新增列"},
    "stk_prior_preserved": {
        "en": "Prior stacked columns preserved",
        "vi": "Đã giữ nguyên các cột stack trước đó",
        "zh": "已保留此前堆叠列",
    },
    # Spec Limits Dialog
    "spec_title": {"en": "Spec Limits Editor", "vi": "Chỉnh sửa Spec Limits", "zh": "规格限编辑器"},
    "spec_desc": {
        "en": "Edit LSL, Nominal, and USL limits. Supports Ctrl/Cmd+C copy, rectangular TSV paste, and =formula expressions (e.g. =0.56+0.44).",
        "vi": "Sửa LSL, Nominal, USL. Hỗ trợ copy Ctrl/Cmd+C, dán vùng TSV và biểu thức =công thức (vd: =0.56+0.44).",
        "zh": "编辑 LSL、Nominal 与 USL。支持 Ctrl/Cmd+C 复制、矩形 TSV 粘贴及 =公式计算（如 =0.56+0.44）。",
    },
    "spec_search": {"en": "Search columns…", "vi": "Tìm cột…", "zh": "搜索列…"},
    "spec_flt_all": {"en": "All", "vi": "Tất cả", "zh": "全部"},
    "spec_flt_missing": {"en": "Missing Spec", "vi": "Chưa có Spec", "zh": "缺失规格"},
    "spec_flt_has": {"en": "Has Spec", "vi": "Đã có Spec", "zh": "已有规格"},
    "spec_apply_filtered": {
        "en": "Apply to Filtered",
        "vi": "Áp dụng cho dòng đang lọc",
        "zh": "应用到筛选结果",
    },
    "spec_col": {"en": "Column", "vi": "Cột", "zh": "列"},
    "spec_fail": {"en": "Current Fail", "vi": "Lỗi hiện tại", "zh": "当前超限"},
    "spec_no_match": {
        "en": "No matching columns.",
        "vi": "Không có cột phù hợp.",
        "zh": "无匹配列。",
    },
    "spec_copied": {
        "en": "Copied visible specs as TSV.",
        "vi": "Đã copy các Spec đang hiển thị dạng TSV.",
        "zh": "已将可见规格复制为 TSV。",
    },
    "spec_ocr_title": {
        "en": "Parse Spec Text / COS # Range / Image Preview",
        "vi": "Đọc Spec text / Dải mã / Xem trước ảnh",
        "zh": "解析规格文本 / 编号范围 / 图像预览",
    },
    "spec_upload_img": {
        "en": "Upload Drawing Image…",
        "vi": "Tải ảnh bản vẽ…",
        "zh": "上传图纸图片…",
    },
    "spec_mode_auto": {"en": "Auto Detect", "vi": "Tự nhận diện", "zh": "自动识别"},
    "spec_parse_btn": {"en": "Parse Text", "vi": "Phân tích text", "zh": "解析文本"},
    "spec_apply_parsed": {
        "en": "Apply to Table",
        "vi": "Điền vào bảng",
        "zh": "应用到表格",
    },
    # Guided Tour
    "tour_title": {
        "en": "Guided Tour — Auto Charting Tool",
        "vi": "Hướng dẫn nhanh — Auto Charting Tool",
        "zh": "快速向导 — Auto Charting Tool",
    },
    "tour_back": {"en": "Back", "vi": "Quay lại", "zh": "上一步"},
    "tour_next": {"en": "Next", "vi": "Tiếp theo", "zh": "下一步"},
    "tour_done": {"en": "Done", "vi": "Hoàn tất", "zh": "完成"},
    "tour_s1_t": {
        "en": "Import Multi-Sheet Excel or CSV",
        "vi": "Nhập Excel nhiều Sheet hoặc CSV",
        "zh": "导入多工作表 Excel 或 CSV",
    },
    "tour_s1_b": {
        "en": "Drop one or more .xlsx/.xlsm/.xlsb/.xls/.csv/.tsv files onto the Launcher. Excel measurement files open the 50×30 Header Row Preview modal with auto-detected serial header row and extracted USL/Nominal/LSL limits.",
        "vi": "Kéo thả một hoặc nhiều file .xlsx/.xlsm/.xlsb/.xls/.csv/.tsv vào Trang chủ. File Excel sẽ mở hộp thoại xem trước 50×30 dòng với dòng tiêu đề gợi ý và giới hạn USL/Nominal/LSL tự động tách.",
        "zh": "将一个或多个 .xlsx/.xlsm/.xlsb/.xls/.csv/.tsv 文件拖放到主页。Excel 测量文件会自动打开 50×30 表头预览弹窗，自动建议序列号表头行并提取 USL/Nominal/LSL。",
    },
    "tour_s2_t": {
        "en": "Error Cleaning & Unit Mapping",
        "vi": "Lọc lỗi & Ghép Mapping List",
        "zh": "异常清洗与单位映射",
    },
    "tour_s2_b": {
        "en": "Pre-mapping cleaning scrubs unambiguous sentinel codes (e.g. 99999, 123456789) and scale-guarded values (999/9999 when bounds/median < 100) while preserving real high-magnitude values and leading-zero IDs. Load a Mapping List to match units by exact + fuzzy SN ratio and filter *vendor* columns.",
        "vi": "Bước lọc lỗi tự động thay thế mã sentinel (99999, 123456789) và giá trị theo thang đo (999/9999 khi trung vị < 100) mà vẫn giữ nguyên số liệu lớn thực tế và mã có số 0 đứng đầu. Tải Mapping List để ghép chính xác/gần đúng và lọc cột *vendor*.",
        "zh": "映射前清洗可剔除明确的哨兵码（如 99999、123456789）及按量级保护的值（中位数 < 100 时的 999/9999），同时保留真实高量级数据与前导零编号。加载映射表支持精确+模糊 SN 匹配及 *vendor* 筛选。",
    },
    "tour_s3_t": {
        "en": "2-Part Build Matrix Join",
        "vi": "Ghép Build Matrix 2 phần",
        "zh": "两段式 Build Matrix 关联",
    },
    "tour_s3_b": {
        "en": "Load a 2-Part Build Matrix workbook with merged cells. Table 1 transposes config summaries; Table 2 expands vertical Component merges and joins active vendors with ' | '. Output headers automatically strip Raw:/ML:/BM: display prefixes.",
        "vi": "Tải Build Matrix 2 phần có ô gộp. Bảng 1 chuyển vị thông tin cấu hình; Bảng 2 mở rộng ô gộp dọc Component và nối các vendor bằng ' | '. Tiêu đề đầu ra tự động bỏ tiền tố Raw:/ML:/BM:.",
        "zh": "加载含合并单元格的两段式 Build Matrix。表 1 转置配置摘要；表 2 展开纵向合并的 Component 并以 ' | ' 连接有效供应商。输出表头自动去除 Raw:/ML:/BM: 前缀。",
    },
    "tour_s4_t": {
        "en": "JMP Data Table & Transforms",
        "vi": "Bảng dữ liệu JMP & Biến đổi cột",
        "zh": "JMP 数据表与列变换",
    },
    "tour_s4_b": {
        "en": "Use the resizable Columns sidebar to search columns and click modeling-type icons to toggle Continuous <-> Nominal. Apply Formulas, Binning, Standardize, Select Where, Subset, Sort, Join, Concatenate, Split, Transpose, and Summary directly in Rust/WASM.",
        "vi": "Dùng thanh bên Cột có thể kéo giãn để tìm kiếm và nhấp biểu tượng kiểu dữ liệu để đổi Continuous <-> Nominal. Chạy Công thức, Chia khoảng, Chuẩn hóa, Chọn có điều kiện, Tách/Sắp xếp/Ghép/Nối/Xoay bảng trực tiếp bằng Rust/WASM.",
        "zh": "使用可调宽的列侧边栏搜索列，点击建模类型图标即可切换 Continuous <-> Nominal。直接在 Rust/WASM 中执行公式、分箱、标准化、条件选择、子集、排序、连接、拼接、拆分、转置与汇总。",
    },
    "tour_s5_t": {
        "en": "Multi-Stack & Spec Limits",
        "vi": "Multi-Stack & Spec Limits",
        "zh": "多层堆叠与规格限",
    },
    "tour_s5_b": {
        "en": "Multi-Stack strictly defaults to Keep All on every stack depth, auto-disambiguating Label 2 / Data 2 so earlier stacks are never overwritten and spec limits propagate. Spec Limits supports filtering, Apply to Filtered, TSV copy/paste, and spec text parsing with 4× Lanczos image preview.",
        "vi": "Multi-Stack luôn mặc định Giữ tất cả (Keep All) ở mọi cấp độ, tự đặt tên Label 2 / Data 2 để không ghi đè dữ liệu cũ và bảo toàn Spec. Hộp thoại Spec Limits hỗ trợ lọc, áp dụng hàng loạt, dán vùng TSV và xem trước ảnh 4× Lanczos.",
        "zh": "多层堆叠在每一层均默认保留全部 (Keep All)，自动重命名为 Label 2 / Data 2 以防覆盖旧列并保留规格限。规格限编辑器支持筛选、批量应用、TSV 粘贴及 4× Lanczos 图纸预览。",
    },
    "tour_s6_t": {
        "en": "Graph Builder, Split View & Exports",
        "vi": "Graph Builder, Chia đôi & Xuất file",
        "zh": "图形生成器、分屏与导出",
    },
    "tour_s6_b": {
        "en": "Toggle Split View to inspect Data Table and Graph Builder side-by-side with live two-way selection sync. Compute all 22 JMP Tabulate statistics and export clean .xlsx, .csv, PNG, SVG, and 1920×1080 .pptx decks 100% offline.",
        "vi": "Bật Chia đôi để xem Bảng dữ liệu và Graph Builder song song với đồng bộ chọn dòng hai chiều. Tính đủ 22 chỉ số Tabulate và xuất .xlsx, .csv, PNG, SVG, .pptx 1920×1080 hoàn toàn offline.",
        "zh": "开启分屏即可并排查看数据表与图形生成器，并实时双向同步行选择。支持全部 22 项 Tabulate 统计指标，离线导出 .xlsx、.csv、PNG、SVG 与 1920×1080 .pptx。",
    },
    # Graph Builder & Tabulate
    "web_tool": {"en": "Tool:", "vi": "Công cụ:", "zh": "工具:"},
    "web_reset_axes": {"en": "Reset Axes", "vi": "Đặt lại trục", "zh": "重置坐标轴"},
    "web_show_specs": {"en": "Spec Lines", "vi": "Đường Spec", "zh": "规格线"},
    "web_add_slide": {"en": "+ Add Slide to PPTX", "vi": "+ Thêm Slide PPTX", "zh": "+ 添加幻灯片"},
    "web_columns": {"en": "Columns (click to assign X/Y)", "vi": "Cột (nhấp để gán X/Y)", "zh": "列 (点击分配 X/Y)"},
    "web_zones": {"en": "Zones", "vi": "Vùng vẽ", "zh": "绘图区"},
    "web_elements": {"en": "Elements", "vi": "Thành phần", "zh": "图表元素"},
    "web_local_filter": {"en": "Local Filter", "vi": "Bộ lọc cục bộ", "zh": "局部筛选"},
    "gb_sel_unit": {"en": "selected", "vi": "đã chọn", "zh": "已选"},
    "web_chart_hint": {
        "en": "Drag along X/Y axis to stretch · Scroll to zoom · Double-click axis for Settings · Shift+Drag to pan",
        "vi": "Kéo dọc trục X/Y để giãn giới hạn · Cuộn chuột để zoom · Nhấp đúp trục để cài đặt · Shift+Kéo để di chuyển",
        "zh": "沿 X/Y 轴拖动以拉伸 · 滚轮缩放 · 双击坐标轴设置 · Shift+拖动平移",
    },
    "web_run_tabulate": {"en": "Compute", "vi": "Tính toán", "zh": "计算汇总"},
    "ax_title_y": {"en": "Y Axis Settings", "vi": "Cài đặt trục Y", "zh": "Y 轴设置"},
    "ax_title_x": {"en": "X Axis Settings", "vi": "Cài đặt trục X", "zh": "X 轴设置"},
    "ax_scale_hdr": {"en": "Scale & Range", "vi": "Thang đo & Phạm vi", "zh": "刻度与范围"},
    "ax_scale": {"en": "Scale", "vi": "Thang đo", "zh": "刻度类型"},
    "ax_min": {"en": "Minimum", "vi": "Nhỏ nhất", "zh": "最小值"},
    "ax_max": {"en": "Maximum", "vi": "Lớn nhất", "zh": "最大值"},
    "ax_inc": {"en": "Increment", "vi": "Bước nhảy", "zh": "主刻度间隔"},
    "ax_minor": {"en": "Minor Ticks", "vi": "Vạch chia phụ", "zh": "次刻度数"},
    "ax_orient": {"en": "Label Orientation", "vi": "Hướng nhãn", "zh": "标签方向"},
    "ax_ref_hdr": {
        "en": "Reference Lines & Shaded Allow Ranges",
        "vi": "Đường tham chiếu & Vùng giới hạn",
        "zh": "参考线与允许区间阴影",
    },
    "wasm_blocked_title": {
        "en": "WebAssembly engine blocked or unavailable",
        "vi": "Trình chạy WebAssembly bị chặn hoặc không khả dụng",
        "zh": "WebAssembly 引擎被阻止或不可用",
    },
    "wasm_blocked_desc": {
        "en": "This preview sandbox may block WebAssembly (CSP). Please download and open this .html file directly in Chrome, Safari, or Edge.",
        "vi": "Khung xem trước (sandbox) này có thể chặn WebAssembly (CSP). Vui lòng tải file .html này về và mở trực tiếp bằng Chrome, Safari hoặc Edge.",
        "zh": "当前预览沙箱可能阻止了 WebAssembly (CSP)。请下载此 .html 文件并在 Chrome、Safari 或 Edge 中直接打开。",
    },
}


def build_i18n_bundle() -> dict[str, dict[str, str]]:
    """Merge clean generic desktop keys from `i18n.py` with Web Edition UI copy."""
    bundle: dict[str, dict[str, str]] = {"en": {}, "vi": {}, "zh": {}}
    skip_tokens = ("cosmetic", "author", "hiro", "fatp", "topsub", "keynote")
    for k, vals in TRANSLATIONS.items():
        if not isinstance(vals, dict):
            continue
        en_val = str(vals.get("en", "")).lower()
        if any(tok in en_val for tok in skip_tokens) or "{" in en_val:
            continue
        for lang in ("en", "vi", "zh"):
            if lang in vals:
                bundle[lang][k] = str(vals[lang])
    for k, vals in WEB_I18N.items():
        for lang in ("en", "vi", "zh"):
            bundle[lang][k] = vals[lang]
    return bundle


def main() -> None:
    cmd = [
        "cargo",
        "build",
        "--manifest-path",
        str(ROOT / "rust" / "Cargo.toml"),
        "-p",
        "aco-wasm",
        "--target",
        "wasm32-unknown-unknown",
        "--profile",
        "wasm-release",
    ]
    print("Building aco-wasm (wasm32-unknown-unknown, wasm-release)...")
    subprocess.run(cmd, check=True, cwd=str(ROOT))

    wasm_path = (
        ROOT
        / "rust"
        / "target"
        / "wasm32-unknown-unknown"
        / "wasm-release"
        / "aco_wasm.wasm"
    )
    if not wasm_path.exists():
        raise FileNotFoundError(f"Expected WASM binary missing: {wasm_path}")

    wasm_bytes = wasm_path.read_bytes()
    wasm_b64 = base64.b64encode(wasm_bytes).decode("ascii")

    web_dir = ROOT / "web"
    template = (web_dir / "index.template.html").read_text(encoding="utf-8")

    css_parts = []
    for rel in CSS_FILES:
        p = web_dir / rel
        if not p.exists():
            raise FileNotFoundError(f"Missing CSS file: {p}")
        raw_css = re.sub(r"/\*.*?\*/", "", p.read_text(encoding="utf-8"), flags=re.S)
        raw_css = "\n".join(line.strip() for line in raw_css.splitlines() if line.strip())
        css_parts.append(raw_css)
    css = "\n".join(css_parts)

    bridge_js = "\n".join(
        line for line in (web_dir / "wasm_bridge.js").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("//")
    )

    js_parts = []
    for rel in JS_FILES:
        p = web_dir / rel
        if not p.exists():
            raise FileNotFoundError(f"Missing JS file: {p}")
        lines = [
            line.strip() for line in p.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("//")
        ]
        js_parts.append("\n".join(lines))
    app_js = "\n".join(js_parts)

    i18n_json = json.dumps(build_i18n_bundle(), ensure_ascii=False, separators=(",", ":"))

    html = (
        template.replace("/*__INLINE_CSS__*/", css)
        .replace("__INLINE_WASM_B64__", wasm_b64)
        .replace("/*__INLINE_I18N__*/", i18n_json)
        .replace("/*__INLINE_BRIDGE_JS__*/", bridge_js)
        .replace("/*__INLINE_APP_JS__*/", app_js)
    )

    # Enforce strict zero-CDN offline invariant (HTML tags + CSS url())
    ext_refs = re.findall(r'<(?:script|link)[^>]+(?:src|href)\s*=\s*["\']https?://', html, flags=re.I)
    ext_css = re.findall(r'url\(\s*["\']?https?://', html, flags=re.I)
    if ext_refs or ext_css:
        raise RuntimeError(f"External CDN references forbidden in offline bundle: {ext_refs + ext_css}")

    html_size = len(html.encode("utf-8"))
    if html_size > MAX_HTML_BYTES:
        raise RuntimeError(
            f"Single-file HTML exceeds 3.0 MB ceiling: {html_size / (1024 * 1024):.2f} MB"
        )

    docs_dir = ROOT / "docs"
    dist_dir = ROOT / "dist"
    docs_dir.mkdir(exist_ok=True)
    dist_dir.mkdir(exist_ok=True)

    out_docs = docs_dir / "index.html"
    out_dist = dist_dir / "auto_chart_tool.html"
    out_docs.write_text(html, encoding="utf-8")
    out_dist.write_text(html, encoding="utf-8")
    (docs_dir / ".nojekyll").write_text("", encoding="utf-8")

    print(f"WASM binary : {len(wasm_bytes) / 1024:.1f} KB")
    print(f"Single HTML : {html_size / (1024 * 1024):.2f} MB -> {out_docs}")
    print(f"Dist copy   : {out_dist}")


if __name__ == "__main__":
    main()
