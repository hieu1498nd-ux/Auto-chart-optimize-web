"""Multilingual UI and chart localization (English, Simplified Chinese, Vietnamese)."""
from __future__ import annotations

LANGUAGES: list[tuple[str, str]] = [
    ("en", "English"),
    ("zh", "中文 (简体)"),
    ("vi", "Tiếng Việt"),
]

DEFAULT_LANGUAGE = "en"

TRANSLATIONS: dict[str, dict[str, str]] = {
    # Window & Header
    "app_subtitle": {
        "en": "Cosmetic Measurement Yield & Multi-Spec Analytics",
        "zh": "外观量测良率与多规格图表分析工具",
        "vi": "Phân tích dữ liệu đo ngoại quan & biểu đồ đa tiêu chuẩn",
    },
    "language_label": {
        "en": "Language",
        "zh": "语言",
        "vi": "Ngôn ngữ",
    },
    "version_footer": {
        "en": "{app_name} {version} — Designed & developed by {author}",
        "zh": "{app_name} {version} — 设计与开发：{author}",
        "vi": "{app_name} {version} — Thiết kế & phát triển bởi {author}",
    },
    "open_measurements": {
        "en": "Open Measurements…",
        "zh": "打开量测数据…",
        "vi": "Mở file dữ liệu đo…",
    },
    "open_mapping": {
        "en": "Open Unit Mapping…",
        "zh": "打开映射表…",
        "vi": "Mở file Mapping…",
    },
    "open_build_matrix": {
        "en": "Open Build Matrix…",
        "zh": "打开 Build Matrix…",
        "vi": "Mở Build Matrix…",
    },
    "bm_optional": {
        "en": "Build Matrix: optional",
        "zh": "Build Matrix：可选",
        "vi": "Build Matrix: tùy chọn",
    },
    "mode_topsub_fatp": {
        "en": "Top Sub vs FATP",
        "zh": "Top Sub vs FATP 对比",
        "vi": "So sánh Top Sub vs FATP",
    },
    "meas_not_loaded": {
        "en": "Measurement workbook: not loaded",
        "zh": "量测工作簿：未加载",
        "vi": "File dữ liệu đo: chưa tải",
    },
    "mapping_optional": {
        "en": "Mapping workbook: optional",
        "zh": "映射工作簿：可选",
        "vi": "File Mapping: tùy chọn",
    },

    # Left panel sections (avoid bare '&' which Qt treats as mnemonic accelerator!)
    "sec_data_mapping": {
        "en": "1. Data · Unit Mapping",
        "zh": "1. 数据与序列号映射",
        "vi": "1. Dữ liệu · Ghép nối Mapping",
    },
    "sec_grouping": {
        "en": "2. Vendor · Breakdown Filters",
        "zh": "2. 供应商与分组筛选",
        "vi": "2. Bộ lọc Vendor · Phân nhóm",
    },
    "sec_charts_columns": {
        "en": "3. Chart Types · Measurement Points",
        "zh": "3. 图表类型与量测点位",
        "vi": "3. Loại biểu đồ · Điểm đo",
    },
    "sec_specs": {
        "en": "4. Specification Limits",
        "zh": "4. 规格上下限设置",
        "vi": "4. Cài đặt giới hạn Spec",
    },
    "sec_actions": {
        "en": "5. Generate · Export",
        "zh": "5. 生成图表与导出报告",
        "vi": "5. Tạo biểu đồ · Xuất báo cáo",
    },

    # Controls labels
    "fuzzy_enable": {
        "en": "Allow approximate SN matching",
        "zh": "允许近似匹配序列号",
        "vi": "Cho phép ghép gần đúng",
    },
    "duplicate_mode": {
        "en": "Duplicate SN handling",
        "zh": "重复序列号处理",
        "vi": "Xử lý trùng SN",
    },
    "dup_keep_last_ng": {
        "en": "Keep last + NG",
        "zh": "保留最后一条 + NG 优先",
        "vi": "Giữ lần cuối + ưu tiên NG",
    },
    "dup_keep_last": {
        "en": "Keep last",
        "zh": "保留最后一条",
        "vi": "Giữ lần đo cuối",
    },
    "dup_keep_first": {
        "en": "Keep first",
        "zh": "保留第一条",
        "vi": "Giữ lần đo đầu",
    },
    "auto_map_btn": {
        "en": "Auto-Map Units Before Charting",
        "zh": "自动匹配供应商信息",
        "vi": "Tự động ghép Mapping",
    },
    "vendor_field": {
        "en": "Vendor field (columns / X)",
        "zh": "供应商字段 (列 / X)",
        "vi": "Trường Vendor (cột / X)",
    },
    "search_vendor_field": {
        "en": "Search vendor field…",
        "zh": "搜索供应商字段…",
        "vi": "Tìm trường Vendor…",
    },
    "vendor_values": {
        "en": "Vendor values",
        "zh": "供应商筛选",
        "vi": "Giá trị Vendor",
    },
    "breakdown_field": {
        "en": "Breakdown field (rows / Y)",
        "zh": "细分字段 (行 / Y)",
        "vi": "Trường phân tách (hàng / Y)",
    },
    "search_breakdown_field": {
        "en": "Search breakdown field…",
        "zh": "搜索细分字段…",
        "vi": "Tìm trường phân tách…",
    },
    "breakdown_values": {
        "en": "Breakdown values",
        "zh": "细分筛选",
        "vi": "Giá trị phân tách",
    },
    "select_all": {
        "en": "All",
        "zh": "全选",
        "vi": "Tất cả",
    },
    "select_none": {
        "en": "None",
        "zh": "清空",
        "vi": "Bỏ chọn",
    },
    "select_visible": {
        "en": "Select all",
        "zh": "全选",
        "vi": "Chọn hết",
    },
    "clear_selection": {
        "en": "Clear",
        "zh": "清除",
        "vi": "Bỏ chọn",
    },
    "chart_types_label": {
        "en": "Chart types (multi-select)",
        "zh": "图表类型 (可多选)",
        "vi": "Loại biểu đồ (chọn nhiều)",
    },
    "find_measurements": {
        "en": "Filter measurement columns…",
        "zh": "搜索量测点位列…",
        "vi": "Tìm kiếm cột điểm đo…",
    },
    "numeric_columns": {
        "en": "Measurement columns",
        "zh": "数值量测点位列",
        "vi": "Cột điểm đo",
    },
    "selected_count": {
        "en": "{selected}/{total}",
        "zh": "{selected}/{total}",
        "vi": "{selected}/{total}",
    },
    "spec_mode": {
        "en": "Spec mode",
        "zh": "规格模式",
        "vi": "Chế độ Spec",
    },
    "single_spec": {
        "en": "Single Spec",
        "zh": "单一规格",
        "vi": "Single Spec",
    },
    "multi_spec": {
        "en": "Multi Spec",
        "zh": "多区间规格",
        "vi": "Multi Spec",
    },
    "usl": {
        "en": "USL",
        "zh": "规格上限 (USL)",
        "vi": "Giới hạn trên (USL)",
    },
    "target_nominal": {
        "en": "Target / Nominal",
        "zh": "目标值 (Target)",
        "vi": "Mục tiêu (Target)",
    },
    "lsl": {
        "en": "LSL",
        "zh": "规格下限 (LSL)",
        "vi": "Giới hạn dưới (LSL)",
    },
    "col_start_point": {
        "en": "Start Point",
        "zh": "起始点位",
        "vi": "Điểm bắt đầu",
    },
    "col_end_point": {
        "en": "End Point",
        "zh": "结束点位",
        "vi": "Điểm kết thúc",
    },
    "add_spec_row": {
        "en": "Add Row",
        "zh": "添加行",
        "vi": "Thêm dòng",
    },
    "delete_spec_row": {
        "en": "Delete Row",
        "zh": "删除行",
        "vi": "Xóa dòng",
    },
    "import_csv": {
        "en": "Import CSV",
        "zh": "导入 CSV",
        "vi": "Nhập CSV",
    },
    "export_csv": {
        "en": "Export CSV",
        "zh": "导出 CSV",
        "vi": "Xuất CSV",
    },
    "auto_fill_sheet_specs": {
        "en": "Auto-Fill from Sheet Limits",
        "zh": "从工作表自动读取规格",
        "vi": "Tự điền Spec từ Sheet",
    },
    "max_lines": {
        "en": "Max lines per panel",
        "zh": "每图最大曲线数",
        "vi": "Số đường tối đa / khung",
    },
    "show_fail_toggle": {
        "en": "Show Fail / Out-of-Spec units",
        "zh": "高亮显示超规 (Fail) 机台",
        "vi": "Hiển thị máy lỗi (Fail / OOS)",
    },
    "build_chart": {
        "en": "Build Chart",
        "zh": "生成图表",
        "vi": "Tạo biểu đồ",
    },
    "save_png": {
        "en": "Save PNG…",
        "zh": "保存 PNG…",
        "vi": "Lưu PNG…",
    },
    "save_pdf": {
        "en": "Save PDF…",
        "zh": "导出 PDF…",
        "vi": "Xuất PDF…",
    },
    "export_excel": {
        "en": "Export Excel…",
        "zh": "导出 Excel…",
        "vi": "Xuất Excel…",
    },
    "save_pptx": {
        "en": "Save PPTX…",
        "zh": "导出 PPTX…",
        "vi": "Lưu PPTX…",
    },
    "stretch_x": {
        "en": "X:",
        "zh": "横拉:",
        "vi": "Giãn X:",
    },
    "stretch_y": {
        "en": "Y:",
        "zh": "纵拉:",
        "vi": "Giãn Y:",
    },
    "stretch_reset": {
        "en": "1:1",
        "zh": "1:1",
        "vi": "1:1",
    },
    "stretch_tooltip": {
        "en": "Stretch chart horizontally (X) or vertically (Y) to spread dense labels",
        "zh": "自由拉伸图表横轴 (X) 或纵轴 (Y)，避免数值拥挤",
        "vi": "Kéo giãn biểu đồ theo chiều ngang (X) hoặc dọc (Y) để nhìn rõ trục X/Y",
    },
    "bm_bridge_btn": {
        "en": "Bridge Build Matrix",
        "zh": "桥接 Build Matrix",
        "vi": "Ghép Build Matrix (bắc cầu)",
    },
    "dlg_open_bm": {
        "en": "Open Build Matrix Workbook",
        "zh": "打开 Build Matrix 工作簿",
        "vi": "Mở file Build Matrix",
    },
    "status_bm_loaded": {
        "en": "Build Matrix loaded & transposed ({rows} configs × {cols} fields).",
        "zh": "Build Matrix 已加载并转置（{rows} 个 Config × {cols} 个字段）。",
        "vi": "Đã tải & chuyển vị Build Matrix ({rows} config × {cols} trường).",
    },
    "status_bm_bridged": {
        "en": "Bridged Build Matrix: matched {matched:,} / {total:,} units ({rate:.1f}%), added {cols} breakdown fields.",
        "zh": "已桥接 Build Matrix：匹配 {matched:,} / {total:,} 台（{rate:.1f}%），新增 {cols} 个细分字段。",
        "vi": "Đã ghép Build Matrix: khớp {matched:,} / {total:,} máy ({rate:.1f}%), thêm {cols} trường phân tách.",
    },
    "ts_window_title": {
        "en": "Top Sub vs FATP Fleet Comparison",
        "zh": "Top Sub 与 FATP Fleet 数据对比",
        "vi": "So sánh Top Sub vs FATP Fleet",
    },
    "ts_open_topsub": {
        "en": "1. Open Top Sub Data…",
        "zh": "1. 打开 Top Sub 数据…",
        "vi": "1. Mở dữ liệu Top Sub…",
    },
    "ts_open_fatp": {
        "en": "2. Open FATP Fleet Data…",
        "zh": "2. 打开 FATP Fleet 数据…",
        "vi": "2. Mở dữ liệu FATP Fleet…",
    },
    "ts_open_mapping": {
        "en": "3. Open Mapping List…",
        "zh": "3. 打开 Mapping List…",
        "vi": "3. Mở Mapping List…",
    },
    "ts_not_loaded": {
        "en": "Not loaded",
        "zh": "未加载",
        "vi": "Chưa tải",
    },
    "ts_sec_bridge": {
        "en": "Unit SN ↔ Top Case SN Mapping",
        "zh": "机台 SN ↔ Top Case SN 桥接映射",
        "vi": "Ghép nối Unit SN ↔ Top Case SN",
    },
    "ts_bridge_btn": {
        "en": "Map Top Sub ↔ FATP Units",
        "zh": "执行 Top Sub ↔ FATP 桥接匹配",
        "vi": "Ghép nối Top Sub ↔ FATP",
    },
    "ts_sec_points": {
        "en": "Paired Measurement Points",
        "zh": "配对量测点位 (Top Sub ↔ FATP)",
        "vi": "Điểm đo tương ứng (Top Sub ↔ FATP)",
    },
    "ts_chart_boxplot": {
        "en": "Paired Box Plot + Mean Curve (Top Sub vs FATP)",
        "zh": "配对箱线图 + 均值连线 (Top Sub vs FATP)",
        "vi": "Box Plot phân bố + nối đường Mean (Top Sub vs FATP)",
    },
    "ts_chart_fail_lines": {
        "en": "Fail Unit Trajectory (Top Sub → FATP)",
        "zh": "不良机台变化曲线 (Top Sub → FATP)",
        "vi": "Đường dữ liệu máy Fail (Top Sub → FATP)",
    },
    "ts_no_fail_units": {
        "en": "No Fail units found for current specification limits.",
        "zh": "当前规格下未检测到不良 (Fail) 机台。",
        "vi": "Không có máy Fail nào theo giới hạn Spec hiện tại.",
    },
    "start_over": {
        "en": "Start Over",
        "zh": "重置全部",
        "vi": "Làm lại từ đầu",
    },

    # Preview & Toolbar
    "chart_page_empty": {
        "en": "Chart 0 / 0",
        "zh": "图表 0 / 0",
        "vi": "Biểu đồ 0 / 0",
    },
    "chart_page_fmt": {
        "en": "Chart {idx} / {total} — {name}",
        "zh": "图表 {idx} / {total} — {name}",
        "vi": "Biểu đồ {idx} / {total} — {name}",
    },
    "fit_to_frame": {
        "en": "Fit Frame",
        "zh": "适应窗口",
        "vi": "Vừa khung hình",
    },
    "actual_size": {
        "en": "100%",
        "zh": "100%",
        "vi": "100%",
    },
    "zoom_in": {
        "en": "Zoom In",
        "zh": "放大",
        "vi": "Phóng to",
    },
    "zoom_out": {
        "en": "Zoom Out",
        "zh": "缩小",
        "vi": "Thu nhỏ",
    },
    "zoom_reset": {
        "en": "Reset View",
        "zh": "重置视图",
        "vi": "Đặt lại góc nhìn",
    },
    "empty_preview_title": {
        "en": "No Chart Generated Yet",
        "zh": "尚未生成图表",
        "vi": "Chưa có biểu đồ nào được tạo",
    },
    "empty_preview_hint": {
        "en": "1. Open a measurement Excel file (PE Format or Insight Raw)\n2. Optionally load & auto-map a Unit Mapping file\n3. Choose measurement columns, configure Single/Multi Spec, and click Build Chart",
        "zh": "1. 打开量测 Excel 文件（PE 格式或 Insight Raw）\n2. 可选加载并自动匹配映射表 (Unit Mapping)\n3. 选择量测列与规格上下限，点击「生成图表」",
        "vi": "1. Mở file Excel dữ liệu đo (PE Format hoặc Insight Raw)\n2. Tùy chọn tải & ghép nối file Unit Mapping\n3. Chọn cột điểm đo, cấu hình Single/Multi Spec và nhấn «Tạo biểu đồ»",
    },

    # Tables
    "vendor_commonality_title": {
        "en": "Vendor Pass / Fail Commonality",
        "zh": "供应商良率统计 (Pass / Fail)",
        "vi": "Thống kê Pass / Fail theo Vendor",
    },
    "fail_sn_title": {
        "en": "Fail SN List",
        "zh": "超规序列号列表 (Fail SN)",
        "vi": "Danh sách SN lỗi (Fail SN)",
    },
    "fail_sn_hint": {
        "en": "Select row(s) to overlay specific Fail SNs on the Pass baseline",
        "zh": "选择行可仅在 Pass 基准上叠加指定 Fail SN",
        "vi": "Chọn dòng để chỉ phủ SN lỗi đó lên nền các máy Pass",
    },
    "col_fail_n": {"en": "Fail N", "zh": "不良数", "vi": "Số Fail"},
    "col_fail_pct": {"en": "Fail % of Total", "zh": "不良占比 %", "vi": "% Fail / Tổng"},
    "col_pass_n": {"en": "Pass N", "zh": "良品数", "vi": "Số Pass"},
    "col_pass_pct": {"en": "Pass % of Total", "zh": "良品占比 %", "vi": "% Pass / Tổng"},
    "col_total_n": {"en": "Total N", "zh": "总数", "vi": "Tổng số"},
    "col_fail_sn": {"en": "Fail SN", "zh": "不良 SN", "vi": "SN lỗi"},
    "col_fail_pos": {"en": "Fail Position", "zh": "不良点位", "vi": "Vị trí lỗi"},
    "col_fail_val": {"en": "Fail Value", "zh": "不良数值", "vi": "Giá trị lỗi"},

    # Chart type display labels (internal IDs remain English for compatibility)
    "chart_Multi-Line Trend Chart": {
        "en": "Multi-Line Trend Chart",
        "zh": "多曲线趋势图 (Multi-Line)",
        "vi": "Biểu đồ đường xu hướng (Multi-Line)",
    },
    "chart_Vendor Comparison Chart": {
        "en": "Vendor Comparison Chart",
        "zh": "供应商均值对比图",
        "vi": "Biểu đồ so sánh Vendor",
    },
    "chart_Average Trend Chart": {
        "en": "Average Trend Chart",
        "zh": "均值趋势图",
        "vi": "Biểu đồ xu hướng trung bình",
    },
    "chart_Box Plot by Vendor": {
        "en": "Box Plot by Vendor",
        "zh": "箱线图 (Box Plot)",
        "vi": "Biểu đồ hộp (Box Plot)",
    },
    "chart_Histogram": {
        "en": "Histogram",
        "zh": "直方图 (Histogram)",
        "vi": "Biểu đồ tần suất (Histogram)",
    },
    "chart_Scatter Plot": {
        "en": "Scatter Plot",
        "zh": "散点图 (Scatter)",
        "vi": "Biểu đồ phân tán (Scatter)",
    },
    "chart_Control/SPC Chart": {
        "en": "Control/SPC Chart",
        "zh": "管制图 (Control/SPC)",
        "vi": "Biểu đồ kiểm soát (Control/SPC)",
    },
    "chart_Top Sub vs FATP Box Plot": {
        "en": "Paired Box Plot + Mean Curve (Top Sub vs FATP)",
        "zh": "配对箱线图 + 均值连线 (Top Sub vs FATP)",
        "vi": "Box Plot phân bố + nối đường Mean (Top Sub vs FATP)",
    },
    "chart_Top Sub vs FATP Fail Lines": {
        "en": "Fail Unit Trajectory (Top Sub → FATP)",
        "zh": "不良机台变化曲线 (Top Sub → FATP)",
        "vi": "Đường dữ liệu máy Fail (Top Sub → FATP)",
    },

    # Chart axis & title labels
    "axis_meas_point": {
        "en": "Measurement Point",
        "zh": "量测点位",
        "vi": "Điểm đo",
    },
    "axis_meas_value": {
        "en": "Measurement Value",
        "zh": "量测值",
        "vi": "Giá trị đo",
    },
    "axis_frequency": {
        "en": "Frequency",
        "zh": "频数",
        "vi": "Tần suất",
    },
    "axis_unit_row": {
        "en": "Unit / Row",
        "zh": "机台 / 行号",
        "vi": "Máy / Dòng",
    },
    "all_units": {
        "en": "All units",
        "zh": "全部机台",
        "vi": "Tất cả máy",
    },
    "no_measurements": {
        "en": "No measurements",
        "zh": "无量测数据",
        "vi": "Không có dữ liệu đo",
    },
    "legend_pass": {
        "en": "Pass units",
        "zh": "良品 (Pass)",
        "vi": "Đạt (Pass)",
    },
    "legend_fail": {
        "en": "Fail / OOS",
        "zh": "超规 (Fail)",
        "vi": "Lỗi (Fail / OOS)",
    },

    # Dialogs & Messages
    "dlg_open_meas": {
        "en": "Open Measurement Workbook",
        "zh": "打开量测工作簿",
        "vi": "Mở file dữ liệu đo",
    },
    "dlg_open_map": {
        "en": "Open Unit Mapping Workbook",
        "zh": "打开映射工作簿",
        "vi": "Mở file Unit Mapping",
    },
    "dlg_select_sheets_title": {
        "en": "Select Measurement Worksheets",
        "zh": "选择量测工作表",
        "vi": "Chọn trang tính (Worksheet)",
    },
    "dlg_select_sheets_hint": {
        "en": "Select one or more sheets. Each selected sheet opens in its own window.",
        "zh": "可选择一个或多个工作表，每个工作表将在独立窗口中打开。",
        "vi": "Chọn một hoặc nhiều sheet. Mỗi sheet sẽ mở trong cửa sổ riêng.",
    },
    "dlg_insight_header_title": {
        "en": "Insight Raw — Select Header Row",
        "zh": "Insight Raw — 选择表头行",
        "vi": "Insight Raw — Chọn dòng tiêu đề (Header)",
    },
    "dlg_insight_header_prompt": {
        "en": "Excel row number containing column headers (preview below):",
        "zh": "请输入包含列标题的 Excel 行号（下方为前几行预览）：",
        "vi": "Nhập số dòng Excel chứa tên cột (xem trước bên dưới):",
    },
    "dlg_multi_sheets_q": {
        "en": "Open {count} sheets in separate windows?",
        "zh": "是否在独立窗口中打开 {count} 个工作表？",
        "vi": "Mở {count} sheet trong các cửa sổ riêng biệt?",
    },
    "dlg_export_opts_title": {
        "en": "Select Report Contents",
        "zh": "选择报告内容",
        "vi": "Chọn nội dung báo cáo xuất",
    },
    "opt_charts": {"en": "Charts", "zh": "图表", "vi": "Biểu đồ"},
    "opt_summary": {
        "en": "Vendor commonality summary",
        "zh": "供应商良率汇总表",
        "vi": "Bảng tổng hợp Pass/Fail theo Vendor",
    },
    "opt_stats": {
        "en": "Engineering statistics",
        "zh": "工程统计数据 (Cp/Cpk/Yield)",
        "vi": "Thống kê kỹ thuật (Cp/Cpk/Yield)",
    },
    "opt_failures": {
        "en": "Fail SN list",
        "zh": "超规 SN 列表",
        "vi": "Danh sách Fail SN",
    },
    "opt_data": {
        "en": "Mapped / filtered data (Excel only)",
        "zh": "已映射与筛选数据（仅 Excel）",
        "vi": "Dữ liệu đã ghép & lọc (chỉ Excel)",
    },
    "dlg_open_report_title": {
        "en": "Open Exported Report?",
        "zh": "打开导出的报告？",
        "vi": "Mở báo cáo vừa xuất?",
    },
    "dlg_open_report_msg": {
        "en": "Open the exported file now?\n{path}",
        "zh": "是否立即打开导出的报告？\n{path}",
        "vi": "Bạn có muốn mở file vừa xuất ngay bây giờ?\n{path}",
    },
    "error_title": {
        "en": "Analyzer Error",
        "zh": "分析器错误",
        "vi": "Lỗi phân tích",
    },

    # Status messages
    "status_ready": {
        "en": "Ready. Open a measurement Excel file to begin.",
        "zh": "就绪。请打开量测 Excel 文件以开始。",
        "vi": "Sẵn sàng. Hãy mở file Excel dữ liệu đo để bắt đầu.",
    },
    "status_loaded_rows": {
        "en": "Loaded {rows:,} units from '{sheet}'{extra}.",
        "zh": "已从「{sheet}」加载 {rows:,} 条记录{extra}。",
        "vi": "Đã tải {rows:,} máy từ sheet «{sheet}»{extra}.",
    },
    "status_skipped_limits": {
        "en": " (extracted & skipped {n} embedded limit rows)",
        "zh": "（已识别并跳过 {n} 行内置规格行）",
        "vi": " (đã nhận diện & bỏ qua {n} dòng tiêu đề USL/LSL)",
    },
    "status_mapping_loaded": {
        "en": "Mapping workbook loaded ({rows:,} rows).",
        "zh": "映射工作簿已加载（{rows:,} 行）。",
        "vi": "Đã tải file Mapping ({rows:,} dòng).",
    },
    "status_mapped": {
        "en": "Mapped {matched:,} / {total:,} units ({rate:.1f}%; approx: {fuzzy}).",
        "zh": "已匹配 {matched:,} / {total:,} 台机台（匹配率 {rate:.1f}%；近似匹配 {fuzzy}）。",
        "vi": "Đã ghép {matched:,} / {total:,} máy ({rate:.1f}%; gần đúng: {fuzzy}).",
    },
    "status_selection_changed": {
        "en": "Selections updated. Click Build Chart to refresh.",
        "zh": "配置已变更，请点击「生成图表」刷新。",
        "vi": "Cấu hình đã thay đổi. Nhấn «Tạo biểu đồ» để cập nhật.",
    },
    "status_charts_ready": {
        "en": "Charts ready ({pages} page(s)) — {units:,} units · Pass: {passed:,} · Fail: {failed:,} · Yield: {yield_str}",
        "zh": "图表已就绪（{pages} 页）— 共 {units:,} 台 · 良品: {passed:,} · 不良: {failed:,} · 良率: {yield_str}",
        "vi": "Biểu đồ sẵn sàng ({pages} trang) — {units:,} máy · Pass: {passed:,} · Fail: {failed:,} · Yield: {yield_str}",
    },
    "status_fail_overlay": {
        "en": "Showing all {passed:,} Pass units + {sel} selected Fail SN(s).",
        "zh": "当前显示全部 {passed:,} 台良品 + 已选 {sel} 个不良 SN。",
        "vi": "Đang hiển thị toàn bộ {passed:,} máy Pass + {sel} SN Fail đã chọn.",
    },
    "status_saved_png": {
        "en": "Chart PNG saved: {path}",
        "zh": "图表 PNG 已保存：{path}",
        "vi": "Đã lưu ảnh PNG: {path}",
    },
    "status_exported_report": {
        "en": "Report exported: {path}",
        "zh": "报告已导出：{path}",
        "vi": "Đã xuất báo cáo: {path}",
    },
    "status_export_cancelled": {
        "en": "Report export cancelled.",
        "zh": "已取消导出报告。",
        "vi": "Đã hủy xuất báo cáo.",
    },
    "status_imported_specs": {
        "en": "Imported {count} spec range(s); order auto-aligned to X-axis.",
        "zh": "已导入 {count} 条规格区间，将按 X 轴顺序自动对齐。",
        "vi": "Đã nhập {count} vùng Spec; thứ tự sẽ tự khớp theo trục X.",
    },
    "status_exported_specs": {
        "en": "Spec ranges exported: {path}",
        "zh": "规格区间已导出：{path}",
        "vi": "Đã xuất file CSV Spec: {path}",
    },
    "status_auto_filled_specs": {
        "en": "Auto-filled {count} spec range(s) from embedded sheet USL/LSL limits.",
        "zh": "已从工作表内置 USL/LSL 自动填充 {count} 条规格区间。",
        "vi": "Đã tự điền {count} vùng Spec từ dòng USL/LSL có sẵn trong sheet.",
    },
    "status_no_sheet_specs": {
        "en": "No embedded USL/LSL limit rows found for the selected columns.",
        "zh": "当前所选列未检测到内置 USL/LSL 规格行。",
        "vi": "Không tìm thấy dòng giới hạn USL/LSL tích hợp cho các cột đã chọn.",
    },
    "status_reset": {
        "en": "Session reset complete.",
        "zh": "已重置全部数据。",
        "vi": "Đã đặt lại phiên làm việc.",
    },
    "err_load_meas_first": {
        "en": "Load measurement data first.",
        "zh": "请先加载量测数据。",
        "vi": "Vui lòng tải file dữ liệu đo trước.",
    },
    "err_load_both_first": {
        "en": "Load both measurement and mapping workbooks first.",
        "zh": "请先加载量测数据与映射工作簿。",
        "vi": "Vui lòng tải cả file dữ liệu đo và file Mapping trước.",
    },
    "err_select_cols": {
        "en": "Select at least one numeric measurement column.",
        "zh": "请至少选择一个数值量测列。",
        "vi": "Vui lòng chọn ít nhất một cột điểm đo dạng số.",
    },
    "err_select_chart": {
        "en": "Select at least one chart type.",
        "zh": "请至少选择一种图表类型。",
        "vi": "Vui lòng chọn ít nhất một loại biểu đồ.",
    },
    "err_build_first": {
        "en": "Build charts first before exporting.",
        "zh": "请先生成图表后再导出。",
        "vi": "Vui lòng tạo biểu đồ trước khi xuất.",
    },
    "err_no_rows": {
        "en": "Current filters leave no rows to plot.",
        "zh": "当前筛选条件无匹配数据。",
        "vi": "Bộ lọc hiện tại không còn dòng dữ liệu nào.",
    },
    "err_map_topsub_first": {
        "en": "Map Top Sub and FATP units first.",
        "zh": "请先完成 Top Sub 与 FATP 序列号映射。",
        "vi": "Vui lòng ánh xạ cặp đơn vị Top Sub và FATP trước.",
    },
    "err_invalid_sample_limit": {
        "en": "Max lines must be a whole number (at least 25).",
        "zh": "最大显示线条数必须为整数（不少于 25）。",
        "vi": "Số đường tối đa phải là số nguyên (tối thiểu 25).",
    },
    # ── v2.3.0 Additions ──
    "btn_theme_dark": {
        "en": "🌙 Dark Mode",
        "zh": "🌙 深色模式",
        "vi": "🌙 Giao diện tối",
    },
    "btn_theme_light": {
        "en": "☀ Light Mode",
        "zh": "☀ 浅色模式",
        "vi": "☀ Giao diện sáng",
    },
    "btn_flatness_heatmap": {
        "en": "Flatness Heatmap",
        "zh": "平面度热力图",
        "vi": "Heatmap Flatness",
    },
    "btn_guide": {
        "en": "? Guide",
        "zh": "? 新手引导",
        "vi": "? Hướng dẫn",
    },
    "dlg_preview_rows_lbl": {
        "en": "Preview rows:",
        "zh": "预览行数：",
        "vi": "Số hàng xem trước:",
    },
    "col_failed_points": {
        "en": "Failed Points",
        "zh": "不良点位",
        "vi": "Các điểm Fail",
    },
    "jmp_ymin": {
        "en": "Y Min:",
        "zh": "Y 下限:",
        "vi": "Y Min:",
    },
    "jmp_ymax": {
        "en": "Y Max:",
        "zh": "Y 上限:",
        "vi": "Y Max:",
    },
    "jmp_ystep": {
        "en": "Y Step:",
        "zh": "步长:",
        "vi": "Bước Y:",
    },
    "jmp_minor": {
        "en": "Minor:",
        "zh": "次刻度:",
        "vi": "Vạch phụ:",
    },
    "jmp_pass_color": {
        "en": "Pass Color",
        "zh": "良品颜色",
        "vi": "Màu Pass",
    },
    "jmp_fail_color": {
        "en": "Fail Color",
        "zh": "不良颜色",
        "vi": "Màu Fail",
    },
    "jmp_hl_color": {
        "en": "Highlight",
        "zh": "高亮颜色",
        "vi": "Màu Highlight",
    },
    "jmp_apply": {
        "en": "Apply",
        "zh": "应用",
        "vi": "Áp dụng",
    },
    "jmp_reset": {
        "en": "Reset",
        "zh": "重置",
        "vi": "Đặt lại",
    },
    "jmp_caption": {
        "en": "Caption Box:",
        "zh": "统计框:",
        "vi": "Caption Box:",
    },
    "jmp_clear_hl": {
        "en": "Clear Highlight",
        "zh": "清除高亮",
        "vi": "Bỏ chọn Unit",
    },
    "jmp_hl_unit": {
        "en": "Highlighted: {sn}",
        "zh": "当前高亮: {sn}",
        "vi": "Đang chọn Unit: {sn}",
    },
    "jmp_toggle_hide": {
        "en": "▾ Chart Controls",
        "zh": "▾ 图表控制面板",
        "vi": "▾ Thanh tinh chỉnh biểu đồ",
    },
    "jmp_toggle_show": {
        "en": "▸ Chart Controls — Click to expand",
        "zh": "▸ 图表控制面板 — 点击展开",
        "vi": "▸ Thanh tinh chỉnh biểu đồ — Bấm để mở rộng",
    },
    "btn_chart_options": {
        "en": "⚙ Chart Options",
        "zh": "⚙ 图表选项",
        "vi": "⚙ Tùy chỉnh biểu đồ",
    },
    "chart_options_title": {
        "en": "Chart Options",
        "zh": "图表选项",
        "vi": "Tùy chỉnh biểu đồ",
    },
    "opt_mean_decimals": {
        "en": "Mean Decimals:",
        "zh": "均值小数位:",
        "vi": "Số thập phân Mean:",
    },
    "btn_close": {
        "en": "Close",
        "zh": "关闭",
        "vi": "Đóng",
    },
    "jmp_per_factor": {
        "en": "Per Factor",
        "zh": "各点均值",
        "vi": "Per Factor",
    },
    "jmp_hl_units_label": {
        "en": "Highlight Unit SN:",
        "zh": "高亮 Unit SN:",
        "vi": "Highlight Unit SN:",
    },
    "jmp_hl_search_ph": {
        "en": "Search or enter SN(s), comma-separated...",
        "zh": "搜索或输入 SN (可用逗号分隔)...",
        "vi": "Tìm hoặc nhập Unit SN (cách nhau dấu phẩy)...",
    },
    "jmp_hl_apply": {
        "en": "Highlight",
        "zh": "高亮",
        "vi": "Highlight",
    },
    "jmp_hl_none": {
        "en": "None",
        "zh": "清空",
        "vi": "None",
    },
    "fail_search_ph": {
        "en": "Search / enter Fail SN(s)...",
        "zh": "搜索 / 输入 Fail SN...",
        "vi": "Tìm / nhập Fail SN...",
    },
    "btn_show_all_fail": {
        "en": "Show All",
        "zh": "全部显示",
        "vi": "Show All",
    },
    "btn_clear_fail_none": {
        "en": "None",
        "zh": "清空",
        "vi": "None",
    },
    "status_auto_filled_single": {
        "en": "Auto-filled Single Spec from sheet limits (USL={usl}, Target={target}, LSL={lsl}).",
        "zh": "已从工作表限制自动填充单规格 (USL={usl}, Target={target}, LSL={lsl})。",
        "vi": "Đã tự điền Single Spec từ sheet (USL={usl}, Target={target}, LSL={lsl}).",
    },
    "status_mapping_low": {
        "en": "Warning: Low mapping rate ({matched:,}/{total:,}, {rate:.1f}%). Check SN columns or enable Fuzzy Match.",
        "zh": "警告：匹配率较低 ({matched:,}/{total:,}, {rate:.1f}%)，请检查 SN 列或启用模糊匹配。",
        "vi": "Cảnh báo: Tỉ lệ ghép thấp ({matched:,}/{total:,}, {rate:.1f}%). Hãy kiểm tra cột SN hoặc bật Fuzzy Match.",
    },
    "status_mapping_zero": {
        "en": "0 units mapped! Check your Unit/Mapping SN columns or enable Fuzzy Match.",
        "zh": "未能匹配任何机台！请检查 SN 列或开启模糊匹配。",
        "vi": "Không ghép được unit nào! Hãy kiểm tra lại cột SN hoặc bật Fuzzy Match.",
    },
    "ts_status_bridged_fuzzy": {
        "en": "Paired {paired:,} units (Top Sub: {ts_n:,}, FATP: {fatp_n:,}, Approx: {fuzzy:,}) across {pts} points.",
        "zh": "已配对 {paired:,} 台 (Top Sub: {ts_n:,}, FATP: {fatp_n:,}, 近似匹配: {fuzzy:,})，共 {pts} 个点位。",
        "vi": "Đã ghép {paired:,} máy (Top Sub: {ts_n:,}, FATP: {fatp_n:,}, Gần đúng: {fuzzy:,}) trên {pts} điểm đo.",
    },
    "help_sec_data": {
        "en": "Import measurement workbook, optional Mapping List (for Vendor info), and optional Build Matrix. Choose SN columns and click Auto-Map.",
        "zh": "导入量测数据、可选 Mapping 表与 Build Matrix。选择 SN 列并点击自动匹配。",
        "vi": "Nhập file dữ liệu đo, file Mapping (để lấy thông tin Vendor) và Build Matrix (tùy chọn). Chọn cột SN rồi nhấn Tự động ghép.",
    },
    "help_sec_vendor": {
        "en": "Choose Vendor (columns) and/or Breakdown (rows). You can pick only one, both, or the same field without empty panels.",
        "zh": "选择供应商（列）和/或细分字段（行）。可单选行、单选列或同字段，不会产生空白图。",
        "vi": "Chọn trường Vendor (cột) và/hoặc Breakdown (hàng). Có thể chỉ chọn 1 chiều, hoặc chọn cùng 1 trường mà không bị biểu đồ trống.",
    },
    "help_sec_charts": {
        "en": "Select chart types and measurement points (X-axis). Click any unit line in the preview to highlight it.",
        "zh": "选择图表类型和量测点位（X 轴）。点击预览图中的任意曲线即可高亮该机台。",
        "vi": "Chọn loại biểu đồ và các điểm đo (trục X). Nhấn trực tiếp vào đường của 1 unit trên biểu đồ để highlight và kiểm tra phân bố.",
    },
    "help_sec_spec": {
        "en": "Set Single Spec or Multi-Spec limits. Auto-Fill reads embedded USL/Target/LSL rows for both modes.",
        "zh": "设置单规格或多规格上下限。自动填充支持单规格与多规格模式。",
        "vi": "Thiết lập giới hạn Spec đơn hoặc đa vùng. Nút Tự điền hỗ trợ cả Single Spec và Multi-Spec.",
    },
    "help_sec_export": {
        "en": "Generate charts and export PNG, PDF, Excel, or PowerPoint reports matching your current chart edits.",
        "zh": "生成图表并导出与当前预览完全一致的 PNG、PDF、Excel 或 PPTX 报告。",
        "vi": "Tạo biểu đồ và xuất báo cáo PNG, PDF, Excel, PPTX đúng theo những gì đã chỉnh sửa trên giao diện.",
    },
    "help_heatmap": {
        "en": "Import raw Top Case / Bottom Case flatness data (2D grid, XYZ, or multi-unit) and drag Z sliders to inspect surface warpage.",
        "zh": "导入 Top Case / Bottom Case 平面度原始数据（二维矩阵、XYZ 或多机台），拖动 Z 轴滑块调节色阶范围。",
        "vi": "Nhập raw data độ phẳng Top Case / Bottom Case (dạng bảng 2D, XYZ hoặc nhiều unit), nhấn Tạo biểu đồ và kéo thanh Z để chỉnh dải màu.",
    },
    "hm_window_title": {
        "en": "Flatness Heatmap (Top Case / Bottom Case)",
        "zh": "平面度热力图 (Top Case / Bottom Case)",
        "vi": "Bản đồ nhiệt Flatness (Top Case / Bottom Case)",
    },
    "hm_step1": {
        "en": "1. Raw Data & Case Type",
        "zh": "1. 原始数据与壳体类型",
        "vi": "1. Dữ liệu thô & Loại vỏ",
    },
    "hm_load_raw": {
        "en": "Open Flatness Raw Data…",
        "zh": "打开平面度原始数据…",
        "vi": "Mở file Raw Data Flatness…",
    },
    "hm_no_file": {
        "en": "No file loaded yet",
        "zh": "尚未加载文件",
        "vi": "Chưa tải file nào",
    },
    "hm_case_type": {
        "en": "Case Type:",
        "zh": "壳体类型:",
        "vi": "Loại Case:",
    },
    "hm_slice": {
        "en": "Unit / View:",
        "zh": "机台 / 视图:",
        "vi": "Unit / Chế độ:",
    },
    "hm_z_controls": {
        "en": "2. Z-Height Range & Style",
        "zh": "2. Z 轴高度范围与样式",
        "vi": "2. Chỉnh chiều cao Z & Hiển thị",
    },
    "hm_auto_z": {
        "en": "Auto-Fit Z Range",
        "zh": "自动适应 Z 范围",
        "vi": "Tự động khớp dải Z",
    },
    "hm_contours": {
        "en": "Show Contour Lines",
        "zh": "显示等高线",
        "vi": "Hiện đường đồng mức",
    },
    "hm_values": {
        "en": "Show Cell Values",
        "zh": "显示网格数值",
        "vi": "Hiện giá trị từng ô",
    },
    "hm_3d": {
        "en": "3D Surface View",
        "zh": "3D 曲面视图",
        "vi": "Xem dạng 3D Surface",
    },
    "hm_export_template": {
        "en": "Export Sample Template…",
        "zh": "导出示例模板…",
        "vi": "Xuất file Template mẫu…",
    },
    "hm_empty_title": {
        "en": "Flatness Heatmap Ready",
        "zh": "平面度热力图已就绪",
        "vi": "Sẵn sàng vẽ Heatmap Flatness",
    },
    "hm_empty_hint": {
        "en": "Load your Top Case / Bottom Case raw data (or export a template to see the format), then click Build Chart.",
        "zh": "加载 Top Case / Bottom Case 原始数据（或先导出模板查看格式），然后点击「生成图表」。",
        "vi": "Tải file raw data Top Case / Bottom Case (hoặc xuất template mẫu), sau đó nhấn «Tạo biểu đồ».",
    },
    "hm_status_ready": {
        "en": "Load flatness raw data and click Build Chart.",
        "zh": "请加载平面度数据并点击「生成图表」。",
        "vi": "Hãy tải file raw data flatness và nhấn Tạo biểu đồ.",
    },
    "hm_status_loaded": {
        "en": "Loaded {name} (detected format: {mode}). Click Build Chart.",
        "zh": "已加载 {name}（格式：{mode}），请点击「生成图表」。",
        "vi": "Đã tải {name} (định dạng: {mode}). Nhấn Tạo biểu đồ để xem.",
    },
    "hm_status_built": {
        "en": "Flatness heatmap generated. Drag Z Min / Z Max sliders to adjust color scale.",
        "zh": "热力图已生成，拖动 Z Min / Z Max 滑块可实时调节高度范围。",
        "vi": "Đã vẽ xong Heatmap Flatness. Kéo thanh trượt Z Min / Z Max để chỉnh dải màu.",
    },
    "hm_status_tpl_saved": {
        "en": "Sample flatness template saved: {path}",
        "zh": "平面度示例模板已保存：{path}",
        "vi": "Đã lưu file template flatness mẫu: {path}",
    },
    "hm_err_no_data": {
        "en": "Load flatness raw data first.",
        "zh": "请先加载平面度原始数据。",
        "vi": "Vui lòng tải file raw data flatness trước.",
    },
    "btn_build": {
        "en": "Build Chart",
        "zh": "生成图表",
        "vi": "Tạo biểu đồ",
    },
    "sec_export": {
        "en": "Export",
        "zh": "导出",
        "vi": "Xuất báo cáo",
    },
    "status_saved_report": {
        "en": "Saved report: {path}",
        "zh": "已保存报告：{path}",
        "vi": "Đã lưu báo cáo: {path}",
    },
    "hm_err_no_chart": {
        "en": "Build the heatmap first before exporting.",
        "zh": "请先生成热力图后再导出。",
        "vi": "Vui lòng vẽ heatmap trước khi xuất.",
    },
    # ── v3.5.0 Additions: Cleaner, Batch Analysis, Quick Summary Report, Full ZH Localization ──
    "tour_default_title": {"en": "Quick Start Guide", "zh": "快速入门指南", "vi": "Hướng dẫn nhanh"},
    "tour_back": {"en": "← Back", "zh": "← 上一步", "vi": "← Quay lại"},
    "tour_next": {"en": "Next →", "zh": "下一步 →", "vi": "Tiếp theo →"},
    "tour_done": {"en": "Done", "zh": "完成", "vi": "Hoàn tất"},
    "tour_step_fmt": {
        "en": "Step {idx} of {total}: {title}",
        "zh": "第 {idx} / {total} 步：{title}",
        "vi": "Bước {idx} / {total}: {title}",
    },
    "hdr_row_prefix": {"en": "Row", "zh": "行", "vi": "Dòng"},
    "hdr_col_prefix": {"en": "Col", "zh": "列", "vi": "Cột"},
    "lbl_meas_sn_col": {
        "en": "Measurement File — SN Column",
        "zh": "量测文件 — SN 列",
        "vi": "File đo — Cột SN",
    },
    "lbl_mapping_sn_col": {
        "en": "Mapping List — SN Column",
        "zh": "Mapping List — SN 列",
        "vi": "Mapping List — Cột SN",
    },
    "lbl_bm_sheet": {
        "en": "Build Matrix — Sheet",
        "zh": "Build Matrix — 工作表",
        "vi": "Build Matrix — Sheet",
    },
    "lbl_bm_mode": {
        "en": "Build Matrix — Mode",
        "zh": "Build Matrix — 模式",
        "vi": "Build Matrix — Chế độ",
    },
    "lbl_bm_config_col": {
        "en": "Mapped Data — Config Column",
        "zh": "已映射数据 — 配置列",
        "vi": "Dữ liệu đã ghép — Cột Config",
    },
    "bm_mode_table1": {
        "en": "Table 1 — Summary / Notes",
        "zh": "表 1 — 汇总 / 备注",
        "vi": "Bảng 1 — Tóm tắt / Ghi chú",
    },
    "bm_mode_table2": {
        "en": "Table 2 — Detailed BOM (Component → Vendor)",
        "zh": "表 2 — 详细物料清单 (组件 → 供应商)",
        "vi": "Bảng 2 — BOM chi tiết (Linh kiện → Vendor)",
    },
    "chk_dedup_on_open": {
        "en": "Deduplicate units when opening Data Table",
        "zh": "打开数据表时自动去重",
        "vi": "Loại bỏ trùng lặp SN khi mở bảng dữ liệu",
    },
    "chk_clean_errors": {
        "en": "Clean error/sentinel points (replace with NaN)",
        "zh": "自动清洗异常/哨兵值（替换为 NaN）",
        "vi": "Tự động làm sạch điểm lỗi (thay bằng NaN)",
    },
    "lbl_custom_sentinels": {
        "en": "Custom error values:",
        "zh": "自定义异常值：",
        "vi": "Giá trị lỗi tùy chỉnh:",
    },
    "ph_custom_sentinels": {
        "en": "e.g. 123456789, 999, 999.99",
        "zh": "例如：123456789, 999, 999.99",
        "vi": "VD: 123456789, 999, 999.99",
    },
    "badge_cleaned_count": {
        "en": "Cleaned: {n:,} pts",
        "zh": "已清洗：{n:,} 点",
        "vi": "Đã làm sạch: {n:,} điểm",
    },
    "grp_launch_workspace": {
        "en": "Launch Workspace",
        "zh": "打开分析工作区",
        "vi": "Mở không gian làm việc",
    },
    "lbl_cta_hint": {
        "en": "Select a workspace mode after loading and mapping your dataset.",
        "zh": "加载并完成数据映射后，请选择下方分析模式。",
        "vi": "Chọn chế độ làm việc sau khi tải và ghép dữ liệu.",
    },
    "btn_jmp_mode": {"en": "JMP Mode", "zh": "JMP 模式", "vi": "Chế độ JMP"},
    "btn_quick_graph_mode": {"en": "Quick Graph Mode", "zh": "快速图表模式", "vi": "Chế độ Quick Graph"},
    "btn_quick_summary_report": {
        "en": "Quick Summary Report",
        "zh": "快速汇总报告",
        "vi": "Báo cáo tổng hợp nhanh",
    },
    "btn_export_mapped_excel": {
        "en": "Export Mapped Excel (.xlsx)",
        "zh": "导出已映射 Excel (.xlsx)",
        "vi": "Xuất Excel đã ghép (.xlsx)",
    },
    "grp_dataset_preview": {
        "en": "Dataset Summary & Preview",
        "zh": "数据摘要与预览",
        "vi": "Tóm tắt & xem trước dữ liệu",
    },
    "stat_rows": {"en": "Rows: {v}", "zh": "行数：{v}", "vi": "Số dòng: {v}"},
    "stat_cols": {"en": "Columns: {v}", "zh": "列数：{v}", "vi": "Số cột: {v}"},
    "stat_numeric": {"en": "Numeric: {v}", "zh": "数值列：{v}", "vi": "Cột số: {v}"},
    "stat_specs": {"en": "Auto Specs: {v}", "zh": "自动规格：{v}", "vi": "Spec tự động: {v}"},
    "batch_banner_text": {
        "en": "Batch Analysis Mode ({count} datasets loaded) — Recommended: run Quick Summary Report to generate slides for all sheets in one click.",
        "zh": "批量分析模式（已加载 {count} 个数据集）— 推荐：使用「快速汇总报告」一键生成全部工作表汇报。",
        "vi": "Chế độ phân tích hàng loạt ({count} bộ dữ liệu) — Khuyến nghị: chạy Báo cáo tổng hợp nhanh để tạo slide cho tất cả sheet.",
    },
    "batch_open_qsr_btn": {
        "en": "Open Quick Summary Report",
        "zh": "打开快速汇总报告",
        "vi": "Mở báo cáo tổng hợp nhanh",
    },
    "batch_dataset_lbl": {
        "en": "Active dataset:",
        "zh": "当前预览数据集：",
        "vi": "Bộ dữ liệu đang xem:",
    },
    "batch_multi_mode_title": {
        "en": "Multiple Worksheets Selected",
        "zh": "已选择多个工作表",
        "vi": "Đã chọn nhiều sheet",
    },
    "batch_multi_mode_msg": {
        "en": "Load {count} sheets in Batch Analysis mode (recommended) or open separate windows?",
        "zh": "是否以「批量分析」模式加载这 {count} 个工作表（推荐），还是分别在独立窗口中打开？",
        "vi": "Tải {count} sheet theo chế độ Phân tích hàng loạt (khuyến nghị) hay mở từng cửa sổ riêng?",
    },
    "batch_btn_batch": {"en": "Batch Analysis", "zh": "批量分析", "vi": "Phân tích hàng loạt"},
    "batch_btn_separate": {"en": "Separate Windows", "zh": "独立窗口", "vi": "Cửa sổ riêng"},
    "dlg_close_save_title": {
        "en": "Save Mapped Data",
        "zh": "保存已映射数据",
        "vi": "Lưu dữ liệu đã ghép",
    },
    "dlg_close_save_msg": {
        "en": "Do you want to export/save your mapped data before closing?",
        "zh": "关闭前是否导出/保存已映射的数据？",
        "vi": "Bạn có muốn xuất/lưu dữ liệu đã ghép trước khi đóng?",
    },
    "btn_save": {"en": "Save", "zh": "保存", "vi": "Lưu"},
    "btn_dont_save": {"en": "Don't Save", "zh": "不保存", "vi": "Không lưu"},
    "btn_cancel": {"en": "Cancel", "zh": "取消", "vi": "Hủy"},
    "ph_filter_meas": {"en": "Filter measurement columns…", "zh": "筛选量测列…", "vi": "Lọc cột đo…"},
    "ph_filter_map": {"en": "Filter mapping columns…", "zh": "筛选映射列…", "vi": "Lọc cột mapping…"},
    "ph_filter_cfg": {"en": "Filter config columns…", "zh": "筛选配置列…", "vi": "Lọc cột config…"},
    "qsr_title": {
        "en": "Quick Summary Report",
        "zh": "快速汇总报告",
        "vi": "Báo cáo tổng hợp nhanh",
    },
    "qsr_format_grp": {"en": "Output Format", "zh": "输出格式", "vi": "Định dạng xuất"},
    "qsr_fmt_keynote": {"en": "Keynote (.key)", "zh": "Keynote (.key)", "vi": "Keynote (.key)"},
    "qsr_fmt_pptx": {"en": "PowerPoint (.pptx)", "zh": "PowerPoint (.pptx)", "vi": "PowerPoint (.pptx)"},
    "qsr_keynote_unavailable": {
        "en": "Keynote (.key) export requires macOS with Keynote.app installed.",
        "zh": "Keynote (.key) 导出需要 macOS 并安装 Keynote 应用。",
        "vi": "Xuất Keynote (.key) yêu cầu macOS có cài đặt Keynote.app.",
    },
    "qsr_meta_grp": {"en": "Slide Header Metadata", "zh": "幻灯片标题信息", "vi": "Thông tin tiêu đề slide"},
    "qsr_project_build": {"en": "Project / Build:", "zh": "项目 / 批次：", "vi": "Dự án / Build:"},
    "qsr_updated_by": {"en": "Last Updated by:", "zh": "最后更新人：", "vi": "Người cập nhật:"},
    "qsr_updated_on": {"en": "Last Updated on:", "zh": "最后更新日期：", "vi": "Ngày cập nhật:"},
    "qsr_btn_today": {"en": "Today", "zh": "今天", "vi": "Hôm nay"},
    "qsr_metrics_grp": {"en": "Metrics to Include", "zh": "包含指标", "vi": "Chỉ số đưa vào báo cáo"},
    "qsr_search_ph": {"en": "Filter metrics or sheets…", "zh": "搜索指标或工作表…", "vi": "Tìm chỉ số hoặc sheet…"},
    "qsr_vendor_grp": {"en": "Vendor Breakdown (Global Override)", "zh": "供应商分组（全局覆盖）", "vi": "Phân nhóm Vendor (Ghi đè toàn cục)"},
    "qsr_vendor_x": {"en": "Vendor X (Group X):", "zh": "供应商 X (Group X)：", "vi": "Vendor X (Group X):"},
    "qsr_vendor_y": {"en": "Vendor Y (Group Y / Overlay):", "zh": "供应商 Y (Group Y / 叠加)：", "vi": "Vendor Y (Group Y / Overlay):"},
    "qsr_vendor_auto": {"en": "Auto (per metric rule)", "zh": "自动（按指标规则）", "vi": "Tự động (theo quy tắc chỉ số)"},
    "qsr_none": {"en": "(None)", "zh": "（无）", "vi": "(Không)"},
    "qsr_btn_export": {"en": "Generate Report…", "zh": "生成报告…", "vi": "Tạo báo cáo…"},
    "qsr_cancelling": {"en": "Cancelling…", "zh": "正在取消…", "vi": "Đang hủy…"},
    "qsr_cancel_export": {"en": "Cancel Export", "zh": "取消导出", "vi": "Hủy xuất"},
    "qsr_hdr_summary": {
        "en": "Detected {metrics} metric group(s) across {sheets} dataset(s) ({rows:,} total rows). Each metric generates one 1920×1080 summary slide.",
        "zh": "已在 {sheets} 个数据集（共 {rows:,} 行）中检测到 {metrics} 组指标。每组指标将生成一页 1920×1080 汇总幻灯片。",
        "vi": "Phát hiện {metrics} nhóm chỉ số trong {sheets} bộ dữ liệu ({rows:,} dòng). Mỗi chỉ số tạo một slide 1920×1080.",
    },
    "qsr_select_one": {
        "en": "Please select at least one metric.",
        "zh": "请至少选择一组指标。",
        "vi": "Vui lòng chọn ít nhất một chỉ số.",
    },
    "qsr_exported_ok": {
        "en": "Exported Quick Summary Report:\n{path}",
        "zh": "快速汇总报告已导出：\n{path}",
        "vi": "Đã xuất báo cáo tổng hợp nhanh:\n{path}",
    },
    # JMP Data Table
    "dt_spec_limits": {"en": "Spec Limits", "zh": "规格限", "vi": "Giới hạn Spec"},
    "dt_spec_ocr": {"en": "Spec from Image", "zh": "图片识别规格", "vi": "Spec từ ảnh"},
    "dt_stack": {"en": "Stack", "zh": "堆叠", "vi": "Gộp cột"},
    "dt_tabulate": {"en": "Tabulate", "zh": "制表", "vi": "Lập bảng"},
    "dt_graph_builder": {"en": "Graph Builder", "zh": "图形生成器", "vi": "Graph Builder"},
    "dt_topsub": {"en": "TopSub vs FATP", "zh": "TopSub vs FATP", "vi": "TopSub vs FATP"},
    "dt_flatness": {"en": "Flatness 2D/3D", "zh": "平面度 2D/3D", "vi": "Độ phẳng 2D/3D"},
    "dt_export": {"en": "Export Excel/CSV", "zh": "导出 Excel/CSV", "vi": "Xuất Excel/CSV"},
    # Graph Builder
    "gb_title": {"en": "Graph Builder", "zh": "图形生成器", "vi": "Graph Builder"},
    "gb_done": {"en": "Done", "zh": "完成", "vi": "Xong"},
    "gb_undo": {"en": "Undo", "zh": "撤销", "vi": "Hoàn tác"},
    "gb_recall": {"en": "Recall", "zh": "恢复默认", "vi": "Khôi phục"},
    "gb_start_over": {"en": "Start Over", "zh": "重新开始", "vi": "Làm lại"},
    "gb_dialog": {"en": "Dialog", "zh": "对话框", "vi": "Hộp thoại"},
    "gb_local_filter": {"en": "Local Data Filter", "zh": "局部数据筛选", "vi": "Bộ lọc dữ liệu"},
    "gb_reset_view": {"en": "Reset View", "zh": "重置视图", "vi": "Đặt lại"},
    # Tabulate
    "tab_title": {"en": "Tabulate", "zh": "制表", "vi": "Lập bảng"},
    "tab_done": {"en": "Done", "zh": "完成", "vi": "Xong"},
    "tab_show_controls": {"en": "Show Controls", "zh": "显示控制面板", "vi": "Hiện bảng điều khiển"},
    "tab_add_agg": {"en": "Add Aggregate Statistics", "zh": "添加汇总统计", "vi": "Thêm thống kê tổng hợp"},
    "tab_default_stats": {"en": "Default Statistics", "zh": "默认统计量", "vi": "Thống kê mặc định"},
    "tab_change_fmt": {"en": "Change Format", "zh": "更改格式", "vi": "Đổi định dạng"},
    # Stack Dialog
    "stk_title": {"en": "Stack Columns", "zh": "堆叠列", "vi": "Gộp cột (Stack)"},
    "stk_keep_all": {"en": "Keep All", "zh": "保留全部", "vi": "Giữ tất cả"},
    "stk_keep_sel": {"en": "Keep Selected", "zh": "仅保留所选", "vi": "Giữ cột đã chọn"},
    "stk_drop_all": {"en": "Drop All", "zh": "丢弃全部", "vi": "Bỏ tất cả"},
    "stk_elim_missing": {"en": "Eliminate missing rows", "zh": "忽略缺失值行", "vi": "Loại dòng trống"},
    # Axis Settings
    "ax_title_y": {"en": "Y Axis Settings", "zh": "Y 轴设置", "vi": "Cài đặt trục Y"},
    "ax_title_x": {"en": "X Axis Settings", "zh": "X 轴设置", "vi": "Cài đặt trục X"},
    "ax_value_order": {"en": "Value Order", "zh": "值顺序", "vi": "Thứ tự giá trị"},
    # Local Filter
    "lf_title": {"en": "Local Data Filter", "zh": "局部数据筛选", "vi": "Bộ lọc dữ liệu cục bộ"},
    # Spec from Image & Chart Options
    "ocr_title": {"en": "Spec from Image", "zh": "从图片识别规格限", "vi": "Nhập Spec từ ảnh"},
    # Common dialog labels
    "btn_ok": {"en": "OK", "zh": "确定", "vi": "OK"},
    "btn_add": {"en": "Add", "zh": "添加", "vi": "Thêm"},
    "btn_update": {"en": "Update", "zh": "更新", "vi": "Cập nhật"},
    "btn_remove": {"en": "Remove", "zh": "移除", "vi": "Xóa"},
    "btn_clear": {"en": "Clear", "zh": "清除", "vi": "Xóa"},
    # Secondary dialog inner labels (Axis Settings, Value Order, Tabulate, Stack, Filter, Spec OCR)
    "ax_grp_scale": {"en": "Scale", "zh": "刻度", "vi": "Thang đo"},
    "ax_grp_tick": {"en": "Tick/Bin Increment", "zh": "刻度/分箱增量", "vi": "Bước chia vạch"},
    "ax_grp_lbl_row": {"en": "Axis Label Row", "zh": "坐标轴标签", "vi": "Nhãn trục"},
    "ax_grp_ref": {"en": "Reference Lines", "zh": "参考线", "vi": "Đường tham chiếu"},
    "ax_grp_preview": {"en": "Preview", "zh": "预览", "vi": "Xem trước"},
    "ax_lbl_type": {"en": "Type:", "zh": "类型：", "vi": "Loại:"},
    "ax_lbl_format": {"en": "Format:", "zh": "格式：", "vi": "Định dạng:"},
    "ax_lbl_width": {"en": "Width", "zh": "宽度", "vi": "Rộng"},
    "ax_lbl_dec": {"en": "Dec", "zh": "小数", "vi": "Thập phân"},
    "ax_chk_thousands": {"en": "Use thousands separator (,)", "zh": "使用千分位分隔符 (,)", "vi": "Dùng dấu phân cách nghìn (,)"},
    "ax_lbl_min": {"en": "Minimum:", "zh": "最小值：", "vi": "Tối thiểu:"},
    "ax_lbl_max": {"en": "Maximum:", "zh": "最大值：", "vi": "Tối đa:"},
    "ax_chk_reverse": {"en": "Reverse Order", "zh": "反向排列", "vi": "Đảo ngược thứ tự"},
    "ax_lbl_inc": {"en": "Increment:", "zh": "增量：", "vi": "Bước nhảy:"},
    "ax_lbl_minor": {"en": "# Minor Ticks:", "zh": "次刻度数：", "vi": "Số vạch phụ:"},
    "ax_lbl_offset": {"en": "Tick Offset:", "zh": "刻度偏移：", "vi": "Độ lệch vạch:"},
    "ax_chk_auto_font": {"en": "Automatic Font Size", "zh": "自动字号", "vi": "Cỡ chữ tự động"},
    "ax_chk_auto_ticks": {"en": "Automatic Tick Marks", "zh": "自动刻度线", "vi": "Vạch chia tự động"},
    "ax_col_ticks": {"en": "Tick Marks", "zh": "刻度线", "vi": "Vạch chia"},
    "ax_col_grid": {"en": "Grid Lines", "zh": "网格线", "vi": "Đường lưới"},
    "ax_col_labels": {"en": "Labels", "zh": "标签", "vi": "Nhãn"},
    "ax_row_major": {"en": "Major", "zh": "主刻度", "vi": "Chính"},
    "ax_row_minor": {"en": "Minor", "zh": "次刻度", "vi": "Phụ"},
    "ax_chk_ticks_inside": {"en": "Tick Marks Inside Graph Frame", "zh": "刻度线位于图框内", "vi": "Vạch chia trong khung"},
    "ax_lbl_orient": {"en": "Label Orientation:", "zh": "标签方向：", "vi": "Hướng nhãn:"},
    "ax_chk_ranges": {"en": "Allow Ranges", "zh": "允许范围", "vi": "Cho phép khoảng"},
    "ax_lbl_value": {"en": "Value:", "zh": "值：", "vi": "Giá trị:"},
    "ax_lbl_min_val": {"en": "Min Value:", "zh": "最小值：", "vi": "Giá trị min:"},
    "ax_lbl_max_val": {"en": "Max Value:", "zh": "最大值：", "vi": "Giá trị max:"},
    "ax_lbl_label": {"en": "Label:", "zh": "标签：", "vi": "Nhãn:"},
    "ax_lbl_line_col": {"en": "Line Color:", "zh": "线条颜色：", "vi": "Màu đường:"},
    "ax_lbl_line_style": {"en": "Line Style:", "zh": "线型：", "vi": "Kiểu đường:"},
    "ax_lbl_lbl_col": {"en": "Label Color:", "zh": "标签颜色：", "vi": "Màu nhãn:"},
    "ax_lbl_lbl_pos": {"en": "Label Position:", "zh": "标签位置：", "vi": "Vị trí nhãn:"},
    "ax_lbl_lbl_side": {"en": "Label Axis Side:", "zh": "标签所在侧：", "vi": "Phía nhãn:"},
    "ax_chk_show_ticks": {"en": "Show Tick Labels", "zh": "显示刻度标签", "vi": "Hiện nhãn vạch"},
    "ax_lbl_wrap": {"en": "Wrap Lines:", "zh": "换行行数：", "vi": "Số dòng ngắt:"},
    "ax_btn_val_order": {"en": "Value Order…", "zh": "值顺序…", "vi": "Thứ tự giá trị…"},
    "ax_hdr_value": {"en": "Value", "zh": "值", "vi": "Giá trị"},
    "ax_hdr_label": {"en": "Label", "zh": "标签", "vi": "Nhãn"},
    "vo_custom_order": {"en": "Custom Order", "zh": "自定义顺序", "vi": "Thứ tự tùy chỉnh"},
    "vo_up": {"en": "Up", "zh": "上移", "vi": "Lên"},
    "vo_down": {"en": "Down", "zh": "下移", "vi": "Xuống"},
    "vo_reverse": {"en": "Reverse", "zh": "反转", "vi": "Đảo ngược"},
    "vo_top": {"en": "Top", "zh": "置顶", "vi": "Lên đầu"},
    "vo_bottom": {"en": "Bottom", "zh": "置底", "vi": "Xuống cuối"},
    "vo_reset": {"en": "Reset", "zh": "重置", "vi": "Đặt lại"},
    "vo_enter_val": {"en": "Enter value", "zh": "输入值", "vi": "Nhập giá trị"},
    "tab_interactive": {"en": "Interactive table", "zh": "交互式表格", "vi": "Bảng tương tác"},
    "tab_instr": {
        "en": "To use the interactive table, drag and drop columns\nor statistics into a drop zone.",
        "zh": "拖放列名或统计量到右侧放置区，\n即可生成交互式汇总表。",
        "vi": "Kéo thả cột hoặc thống kê vào vùng thả\nđể tạo bảng tương tác.",
    },
    "tab_instr_pop": {
        "en": "To add to the table, drag and drop columns or\nstatistics into the column header or row label area\nof the table.",
        "zh": "将列名或统计量拖放到表格的列标题\n或行标签区域以添加汇总项。",
        "vi": "Kéo thả cột hoặc thống kê vào tiêu đề cột\nhoặc vùng nhãn dòng để thêm vào bảng.",
    },
    "tab_drop_cols": {"en": "Drop zone for columns", "zh": "列放置区", "vi": "Vùng thả cột"},
    "tab_drop_rows": {"en": "Drop zone for rows", "zh": "行放置区", "vi": "Vùng thả dòng"},
    "tab_res_cells": {"en": "Resulting Cells", "zh": "汇总单元格", "vi": "Ô kết quả"},
    "tab_hide_controls": {"en": "Hide Controls", "zh": "隐藏控制面板", "vi": "Ẩn bảng điều khiển"},
    "tab_recall": {"en": "Recall", "zh": "恢复默认", "vi": "Khôi phục"},
    "tab_start_over": {"en": "Start Over", "zh": "重新开始", "vi": "Làm lại"},
    "tab_cols_hdr": {"en": "{n} Columns", "zh": "{n} 列", "vi": "{n} cột"},
    "tab_search_ph": {"en": "Enter column name", "zh": "搜索列名", "vi": "Nhập tên cột"},
    "tab_role_freq": {"en": "Freq", "zh": "频数", "vi": "Tần suất"},
    "tab_role_weight": {"en": "Weight", "zh": "权重", "vi": "Trọng số"},
    "tab_role_page": {"en": "Page Column", "zh": "分页列", "vi": "Cột phân trang"},
    "tab_chk_inc_miss": {"en": "Include missing for grouping columns", "zh": "分组列包含缺失值", "vi": "Bao gồm giá trị trống"},
    "tab_chk_ord_cnt": {"en": "Order by count of grouping columns", "zh": "按分组计数排序", "vi": "Sắp xếp theo số lượng"},
    "tab_lbl_page": {"en": "Page:", "zh": "分页：", "vi": "Trang:"},
    "tab_ds_cat_lbl": {"en": "Default statistics for categorical columns:", "zh": "分类列默认统计量：", "vi": "Thống kê mặc định cho cột phân loại:"},
    "tab_ds_num_lbl": {"en": "Default statistics for numeric columns:", "zh": "数值列默认统计量：", "vi": "Thống kê mặc định cho cột số:"},
    "tab_ds_quantile": {"en": "Quantiles percentile (%):", "zh": "分位数百分位 (%)：", "vi": "Phân vị (%):"},
    "tab_cf_count_dec": {"en": "Count decimals (N, All):", "zh": "计数小数位 (N, All)：", "vi": "Số thập phân đếm (N, All):"},
    "tab_cf_pct_dec": {"en": "Percent decimals (%):", "zh": "百分比小数位 (%)：", "vi": "Số thập phân %:"},
    "tab_cf_num_dec": {"en": "Numeric stat decimals:", "zh": "数值统计小数位：", "vi": "Số thập phân thống kê:"},
    "tab_cf_auto": {"en": "Auto (4 sig)", "zh": "自动（4 位有效）", "vi": "Tự động (4 số)"},
    "tab_cf_override_stat": {"en": "Override stat:", "zh": "覆盖统计量：", "vi": "Ghi đè thống kê:"},
    "tab_cf_override_dec": {"en": "Override decimals:", "zh": "覆盖小数位：", "vi": "Số thập phân ghi đè:"},
    "ocr_btn_load": {"en": "Load Spec Image...", "zh": "加载规格图片…", "vi": "Tải ảnh Spec…"},
    "ocr_btn_parse": {"en": "Parse Text -> Spec Table", "zh": "解析文本 → 规格表", "vi": "Phân tích → Bảng Spec"},
    "ocr_lbl_order": {"en": "Column Order:", "zh": "列顺序：", "vi": "Thứ tự cột:"},
    "ocr_lay_default": {"en": "Col3 = Nominal | Col4 = +TOL | Col5 = -TOL (Default)", "zh": "第3列 = Nominal | 第4列 = +TOL | 第5列 = -TOL（默认）", "vi": "Cột3 = Nominal | Cột4 = +TOL | Cột5 = -TOL (Mặc định)"},
    "ocr_lay_minus": {"en": "Col3 = -TOL | Col4 = Nominal | Col5 = +TOL", "zh": "第3列 = -TOL | 第4列 = Nominal | 第5列 = +TOL", "vi": "Cột3 = -TOL | Cột4 = Nominal | Cột5 = +TOL"},
    "ocr_lay_auto": {"en": "Auto-Detect from Header", "zh": "按表头自动识别", "vi": "Tự nhận diện từ tiêu đề"},
    "ocr_hint": {
        "en": "Load a spec table image or paste spec rows below. Supports COS # ranges (e.g. 11AA-11AC, 11DE-11DG) and formulas like =0.56+0.44 in USL/Target/LSL cells (Ctrl/Cmd+C / Ctrl/Cmd+V supported).",
        "zh": "加载规格表图片或在下方粘贴规格行。支持 COS # 范围（如 11AA-11AC、11DE-11DG）及 USL/Target/LSL 单元格公式（如 =0.56+0.44，支持 Ctrl/Cmd+C / V）。",
        "vi": "Tải ảnh bảng Spec hoặc dán dòng Spec bên dưới. Hỗ trợ dải COS # (VD: 11AA-11AC) và công thức như =0.56+0.44 trong ô USL/Target/LSL.",
    },
    "ocr_raw_ph": {"en": "Extracted image text or pasted spec rows appear here...", "zh": "图片识别文本或粘贴的规格行将显示在此处…", "vi": "Văn bản OCR hoặc dòng Spec đã dán hiển thị tại đây…"},
    "ocr_col_start": {"en": "Start Point", "zh": "起点", "vi": "Điểm đầu"},
    "ocr_col_end": {"en": "End Point", "zh": "终点", "vi": "Điểm cuối"},
    "ax_ph_auto": {"en": "Auto", "zh": "自动", "vi": "Tự động"},
    "ax_ph_ref_lbl": {"en": "USL / LSL / Target", "zh": "USL / LSL / 目标值", "vi": "USL / LSL / Mục tiêu"},
    "ax_ph_target": {"en": "Target", "zh": "目标值", "vi": "Mục tiêu"},
    "lf_fav": {"en": "Favorites", "zh": "收藏", "vi": "Yêu thích"},
    "lf_inverse": {"en": "Inverse", "zh": "反选", "vi": "Đảo ngược"},
    "lf_add_cols": {"en": "Add Filter Columns", "zh": "添加筛选列", "vi": "Thêm cột lọc"},
    "lf_search_cols": {"en": "Search columns...", "zh": "搜索列…", "vi": "Tìm cột…"},
    "lf_search_vals": {"en": "Search values...", "zh": "搜索值…", "vi": "Tìm giá trị…"},
    "lf_min": {"en": "Min", "zh": "最小值", "vi": "Min"},
    "lf_max": {"en": "Max", "zh": "最大值", "vi": "Max"},
    "stk_hint": {
        "en": "Select numeric or measurement columns to stack into a single Data column and a Source Label column. Spec limits for stacked columns are preserved.",
        "zh": "选择数值或量测列，堆叠为单个 Data 列与 Source Label 列。原列的规格限将被保留。",
        "vi": "Chọn các cột số/đo lường để gộp thành một cột Data và một cột Label. Giới hạn Spec được giữ nguyên.",
    },
    "stk_grp_select": {"en": "Select Columns", "zh": "选择列", "vi": "Chọn cột"},
    "stk_grp_target": {"en": "Stack Columns", "zh": "堆叠列", "vi": "Cột cần gộp"},
    "stk_sel_all_num": {"en": "Select All Numeric", "zh": "全选数值列", "vi": "Chọn tất cả cột số"},
    "stk_btn_add": {"en": "Stack Columns >>", "zh": "添加堆叠 >>", "vi": "Thêm gộp >>"},
    "stk_btn_rem": {"en": "<< Remove", "zh": "<< 移除", "vi": "<< Xóa"},
    "stk_count": {"en": "{n} columns selected", "zh": "已选 {n} 列", "vi": "Đã chọn {n} cột"},
    "stk_grp_out": {"en": "Output Options", "zh": "输出选项", "vi": "Tùy chọn xuất"},
    "stk_out_name": {"en": "Output table name:", "zh": "输出表名：", "vi": "Tên bảng xuất:"},
    "stk_data_col": {"en": "Stacked Data Column:", "zh": "堆叠数据列名：", "vi": "Cột Data:"},
    "stk_label_col": {"en": "Source Label Column:", "zh": "来源标签列名：", "vi": "Cột Label:"},
    "stk_move_cols": {"en": "Move Columns:", "zh": "移动列：", "vi": "Vị trí cột:"},
    "stk_to_last": {"en": "To Last", "zh": "移至末尾", "vi": "Cuối bảng"},
    "stk_to_first": {"en": "To First", "zh": "移至开头", "vi": "Đầu bảng"},
    "stk_by_row": {"en": "Stack By Row", "zh": "按行堆叠", "vi": "Gộp theo dòng"},
    "stk_grp_non": {"en": "Non-stacked columns", "zh": "未堆叠列", "vi": "Cột không gộp"},
    "stk_est_rows": {"en": "Estimated rows: {r:,} × {c} = {t:,}", "zh": "预计行数：{r:,} × {c} = {t:,}", "vi": "Số dòng ước tính: {r:,} × {c} = {t:,}"},
    # ── v3.6.0 Additions: Vendor CPK Comparison & FA Units Quick Check ──
    "mode_cpk_fa": {
        "en": "CPK && FA Check",
        "zh": "CPK 与 FA 快速核查",
        "vi": "So sánh CPK && FA",
    },
    "cpk_fa_win_title": {
        "en": "Vendor CPK Comparison & FA Units Quick Check",
        "zh": "供应商 CPK 对比与 FA 机台快速核查",
        "vi": "So sánh CPK Vendor & Kiểm tra nhanh FA",
    },
    "cpk_tab_title": {
        "en": "Vendor CPK Comparison",
        "zh": "供应商 CPK 对比",
        "vi": "So sánh CPK Vendor",
    },
    "fa_tab_title": {
        "en": "FA Units Quick Check",
        "zh": "FA 机台快速核查",
        "vi": "Kiểm tra nhanh FA Units",
    },
    "cpk_target_lbl": {"en": "CPK Target:", "zh": "CPK 目标：", "vi": "Mục tiêu CPK:"},
    "cpk_match_excel": {
        "en": "Match Excel MIN(Cpkl, Cpku)",
        "zh": "匹配 Excel MIN(Cpkl, Cpku)",
        "vi": "Khớp công thức Excel MIN(Cpkl, Cpku)",
    },
    "cpk_formula_title": {
        "en": "CPK & Ppk Formulas",
        "zh": "CPK 与 Ppk 计算公式",
        "vi": "Công thức CPK & Ppk",
    },
    "cpk_formula_body": {
        "en": "Sample std: s = ddof=1 (matches Excel STDEV).<br>DoubleSides: CPK = min((USL−x̄)/(3s), (x̄−LSL)/(3s)).<br>SingleSide-USL: CPK = Cpku = (USL−x̄)/(3s).<br>SingleSide-LSL: CPK = Cpkl = (x̄−LSL)/(3s).<br>Check 'Match Excel MIN(Cpkl, Cpku)' to mirror sheets using MIN on 1-sided specs.<br>Ppk equals CPK on unsubgrouped sample data.",
        "zh": "样本标准差：s = ddof=1（与 Excel STDEV 一致）。<br>双侧规格：CPK = min((USL−x̄)/(3s), (x̄−LSL)/(3s))。<br>单侧 USL：CPK = Cpku = (USL−x̄)/(3s)。<br>单侧 LSL：CPK = Cpkl = (x̄−LSL)/(3s)。<br>勾选「匹配 Excel MIN(Cpkl, Cpku)」可复现 Excel 单侧公式。<br>未分组数据下 Ppk 与 CPK 相同。",
        "vi": "Độ lệch chuẩn mẫu: s = ddof=1 (khớp Excel STDEV).<br>Hai phía: CPK = min((USL−x̄)/(3s), (x̄−LSL)/(3s)).<br>Một phía USL: CPK = Cpku = (USL−x̄)/(3s).<br>Một phía LSL: CPK = Cpkl = (x̄−LSL)/(3s).<br>Bật 'Khớp công thức Excel MIN' để đối chiếu file dùng MIN.<br>Ppk bằng CPK với dữ liệu không chia subgroup.",
    },
    "cpk_btn_manual_map": {"en": "Manual Mapping…", "zh": "手动配对 FAI…", "vi": "Ghép thủ công FAI…"},
    "cpk_btn_health_log": {
        "en": "Data Health Log ({n})",
        "zh": "数据健康日志 ({n})",
        "vi": "Nhật ký dữ liệu ({n})",
    },
    "cpk_btn_export": {"en": "Export Excel/CSV…", "zh": "导出 Excel/CSV…", "vi": "Xuất Excel/CSV…"},
    "cpk_btn_save_png": {"en": "Save Chart PNG…", "zh": "保存图表 PNG…", "vi": "Lưu ảnh PNG…"},
    "cpk_status_ready": {
        "en": "Ready. Load Vendor A & B CPK files, or switch to FA Units Quick Check.",
        "zh": "就绪。请加载供应商 A/B CPK 文件，或切换至 FA 机台快速核查。",
        "vi": "Sẵn sàng. Tải file CPK Vendor A/B hoặc chuyển sang Kiểm tra nhanh FA.",
    },
    "cpk_err_load_both": {
        "en": "Load both Vendor A and Vendor B workbooks first.",
        "zh": "请先加载供应商 A 与供应商 B 工作簿。",
        "vi": "Vui lòng tải cả file Vendor A và Vendor B trước.",
    },
    "cpk_health_title": {
        "en": "Data Health Log ({n} items)",
        "zh": "数据健康日志（{n} 条）",
        "vi": "Nhật ký kiểm tra dữ liệu ({n} mục)",
    },
    "cpk_health_search_ph": {"en": "Filter category, sheet, FAI, or message…", "zh": "筛选类别、工作表、FAI 或内容…", "vi": "Lọc loại, sheet, FAI hoặc nội dung…"},
    "cpk_map_dlg_title": {"en": "Manual FAI Mapping (A ↔ B)", "zh": "手动配对 FAI (A ↔ B)", "vi": "Ghép thủ công FAI (A ↔ B)"},
    "cpk_map_dlg_hint": {
        "en": "Select one unpaired FAI from Vendor A and one from Vendor B, then click Pair.",
        "zh": "分别选择一个未配对的供应商 A 与 B 的 FAI，然后点击配对。",
        "vi": "Chọn một FAI chưa ghép ở Vendor A và Vendor B rồi nhấn Ghép.",
    },
    "cpk_map_pair_btn": {"en": "Pair →", "zh": "配对 →", "vi": "Ghép →"},
    "cpk_map_active_lbl": {"en": "Active manual pairs:", "zh": "当前手动配对：", "vi": "Các cặp ghép thủ công:"},
    # ── Round 2 Redesign: Auto-scan Selector + JMP Box Plot + FA Station Picker ──
    "cpk_btn_compare_sel": {
        "en": "Compare Selected",
        "zh": "对比所选项",
        "vi": "So sánh mục đã chọn",
    },
    "cpk_sel_title": {
        "en": "Discovered FAI / SPC",
        "zh": "已识别的 FAI / SPC",
        "vi": "FAI / SPC tìm thấy",
    },
    "cpk_sel_search_ph": {
        "en": "Filter FAI / SPC or sheet…",
        "zh": "筛选 FAI / SPC 或工作表…",
        "vi": "Lọc FAI / SPC hoặc sheet…",
    },
    "cpk_sel_all": {"en": "All", "zh": "全部", "vi": "Tất cả"},
    "cpk_sel_single": {"en": "Single", "zh": "单点", "vi": "1 điểm"},
    "cpk_sel_multi": {"en": "Multi", "zh": "多点", "vi": "Nhiều điểm"},
    "cpk_sel_check_all": {"en": "Select All", "zh": "全选", "vi": "Chọn hết"},
    "cpk_sel_check_none": {"en": "None", "zh": "清空", "vi": "Bỏ chọn"},
    "cpk_badge_single": {"en": "Single ({n} pt)", "zh": "单点 ({n} pt)", "vi": "1 điểm ({n} pt)"},
    "cpk_badge_multi": {"en": "Multi ({n} pts)", "zh": "多点 ({n} pts)", "vi": "Nhiều điểm ({n} pts)"},
    "cpk_col_fai_spc": {"en": "FAI / SPC", "zh": "FAI / SPC", "vi": "FAI / SPC"},
    "cpk_col_type": {"en": "Type", "zh": "类型", "vi": "Loại"},
    "cpk_col_sheet": {"en": "Sheet", "zh": "工作表", "vi": "Sheet"},
    "cpk_col_match": {"en": "Match", "zh": "匹配", "vi": "Khớp"},
    "cpk_show_dots": {"en": "Show Dots", "zh": "显示散点", "vi": "Hiện điểm đo"},
    "cpk_show_outliers": {"en": "Show Outliers", "zh": "显示离群点", "vi": "Hiện outlier"},
    "cpk_show_mean_line": {"en": "Show Mean Line", "zh": "显示均值线", "vi": "Hiện đường Mean"},
    "cpk_err_select_one": {
        "en": "Check at least one FAI / SPC group to compare.",
        "zh": "请至少勾选一个 FAI / SPC 分组进行对比。",
        "vi": "Vui lòng chọn ít nhất một nhóm FAI / SPC để so sánh.",
    },
    # ── Round 3 Redesign: Multi-Vendor CPK + Interactive Axes + Clean Batch FA Split-Pane ──
    "cpk_btn_add_vendor": {
        "en": "+ Add Vendor",
        "zh": "+ 添加供应商",
        "vi": "+ Thêm Vendor",
    },
    "cpk_remove_vendor_tip": {
        "en": "Remove this vendor slot",
        "zh": "移除此供应商",
        "vi": "Xóa vendor này",
    },
    "cpk_vendor_card_title": {
        "en": "Vendor {v}",
        "zh": "供应商 {v}",
        "vi": "Vendor {v}",
    },
    "cpk_vendor_drop_sub": {
        "en": "Drop Excel / CSV or click",
        "zh": "拖放 Excel / CSV 或点击选择",
        "vi": "Thả Excel / CSV hoặc nhấn chọn",
    },
    "cpk_btn_reset_axes": {
        "en": "Reset Axes",
        "zh": "重置坐标轴",
        "vi": "Đặt lại trục",
    },
    "cpk_chart_empty_r3": {
        "en": "Drop Vendor A, B, C, D… raw files to inspect JMP Box Plot + Dots + Outliers.",
        "zh": "拖放供应商 A、B、C、D… 原始文件以查看 JMP 风格箱线图 + 散点 + 离群点。",
        "vi": "Kéo thả file Vendor A, B, C, D… để xem biểu đồ Box Plot + Dots + Outliers kiểu JMP.",
    },
    "cpk_status_multi_discovered": {
        "en": "Loaded {v} vendor(s) · {g} FAI/SPC group(s) across {sh} sheet(s).",
        "zh": "已加载 {v} 个供应商 · 在 {sh} 个工作表中识别到 {g} 个 FAI/SPC 分组。",
        "vi": "Đã tải {v} vendor · Tìm thấy {g} nhóm FAI/SPC trên {sh} sheet.",
    },
    "cpk_err_load_one": {
        "en": "Load at least one vendor workbook first.",
        "zh": "请先加载至少一个供应商工作簿。",
        "vi": "Vui lòng tải ít nhất một file vendor trước.",
    },
    "fa_batch_drop_title": {
        "en": "Drop batch raw FA files (CSV / XLSX / XLSM) — or click to add",
        "zh": "拖放批量原始 FA 文件（CSV / XLSX / XLSM）— 或点击添加",
        "vi": "Thả hàng loạt file raw FA (CSV / XLSX / XLSM) — hoặc nhấn để thêm",
    },
    "fa_batch_drop_empty": {
        "en": "Supports multi-file drop & incremental append. Matching SNs & timestamps (T0, T1, T2…) are auto-detected.",
        "zh": "支持多文件拖放与增量追加，自动识别重复 SN 与测量时间 (T0, T1, T2…)。",
        "vi": "Hỗ trợ thả nhiều file và thêm dần. Tự tìm SN trùng nhau và sắp xếp thời gian (T0, T1, T2…).",
    },
    "fa_btn_clear_files": {
        "en": "Clear",
        "zh": "清空",
        "vi": "Xóa hết",
    },
    "fa_metric_lbl": {
        "en": "Metric:",
        "zh": "指标：",
        "vi": "Metric:",
    },
    "fa_btn_add_unit": {
        "en": "+ Add Unit",
        "zh": "+ 添加机台",
        "vi": "+ Thêm Unit",
    },
    "fa_remove_unit_tip": {
        "en": "Close this unit pane",
        "zh": "关闭此机台面板",
        "vi": "Đóng khung unit này",
    },
    "fa_pane_sn_lbl": {
        "en": "SN:",
        "zh": "SN：",
        "vi": "SN:",
    },
    "fa_pane_empty": {
        "en": "Drop batch CSV / XLSX / XLSM files above to plot unit trajectories.",
        "zh": "请在上方拖放批量 CSV / XLSX / XLSM 文件以绘制机台折线图。",
        "vi": "Thả các file CSV / XLSX / XLSM ở trên để vẽ biểu đồ đường cho từng unit.",
    },
    "fa_col_show": {"en": "Show", "zh": "显示", "vi": "Hiện"},
    "fa_col_order": {"en": "Order", "zh": "序号", "vi": "Thứ tự"},
    "fa_col_time": {"en": "Timestamp", "zh": "测量时间", "vi": "Thời gian đo"},
    "fa_col_label": {"en": "Line Name", "zh": "曲线名称", "vi": "Tên đường"},
    "fa_col_file": {"en": "File", "zh": "来源文件", "vi": "File nguồn"},
    "fa_btn_export_csv": {"en": "Export CSV…", "zh": "导出 CSV…", "vi": "Xuất CSV…"},
    "fa_status_batch_loaded": {
        "en": "Loaded {f} file(s) · {sn} unique SN(s) ({ov} overlapping across ≥2 runs) · {m} metric group(s).",
        "zh": "已加载 {f} 个文件 · {sn} 个唯一 SN（{ov} 个跨 ≥2 次测量重合）· {m} 个指标分组。",
        "vi": "Đã tải {f} file · {sn} SN duy nhất ({ov} SN có ≥2 lần đo) · {m} nhóm metric.",
    },
    "fa_export_empty": {
        "en": "Load FA batch files before exporting.",
        "zh": "请先加载 FA 批量文件再导出。",
        "vi": "Vui lòng tải file FA trước khi xuất.",
    },
    # ── Round 4 Polish: Metric Filter + Auto-Fill Specs + Multi-SPC Sheet Tabs + JMP Hover/Click ──
    "fa_metric_filter_ph": {
        "en": "Filter cols…",
        "zh": "筛选列…",
        "vi": "Lọc cột…",
    },
    "fa_btn_cols_picker": {
        "en": "Cols…",
        "zh": "选列…",
        "vi": "Chọn cột…",
    },
    "fa_cols_dlg_title": {
        "en": "Select Measurement Columns",
        "zh": "选择测量列",
        "vi": "Chọn cột giá trị đo",
    },
    "fa_cols_dlg_hint": {
        "en": "Filter by keyword and check specific station columns to plot together.",
        "zh": "按关键字筛选并勾选要一起绘制的工站列。",
        "vi": "Lọc theo từ khóa và tick chọn các cột muốn vẽ cùng nhau.",
    },
    "fa_cols_spec_only": {
        "en": "Spec Only",
        "zh": "仅含规格",
        "vi": "Chỉ có spec",
    },
    "fa_spec_loaded_badge": {
        "en": "Spec {n}/{tot}",
        "zh": "规格 {n}/{tot}",
        "vi": "Spec {n}/{tot}",
    },
    "fa_spec_varying_badge": {
        "en": "Varying {n}/{tot}",
        "zh": "多值 {n}/{tot}",
        "vi": "Khác nhau {n}/{tot}",
    },
    "fa_spec_none_badge": {
        "en": "No raw spec",
        "zh": "无原始规格",
        "vi": "Không có spec",
    },
    "cpk_btn_export_charts": {
        "en": "Export Charts…",
        "zh": "导出图表…",
        "vi": "Xuất biểu đồ…",
    },
    "cpk_exp_cur_png": {
        "en": "Current Chart (PNG 300 DPI)…",
        "zh": "当前图表 (PNG 300 DPI)…",
        "vi": "Biểu đồ hiện tại (PNG 300 DPI)…",
    },
    "cpk_exp_all_png_dir": {
        "en": "All Checked Charts (PNG Folder)…",
        "zh": "全部勾选图表 (PNG 文件夹)…",
        "vi": "Tất cả biểu đồ đã chọn (thư mục PNG)…",
    },
    "cpk_exp_all_pdf": {
        "en": "All Checked Charts (Multi-page PDF)…",
        "zh": "全部勾选图表 (多页 PDF)…",
        "vi": "Tất cả biểu đồ đã chọn (PDF nhiều trang)…",
    },
    "cpk_status_exported_charts": {
        "en": "Exported {n} chart(s) to {path}",
        "zh": "已导出 {n} 张图表至 {path}",
        "vi": "Đã xuất {n} biểu đồ tới {path}",
    },
    "cpk_preview_tab": {
        "en": "Preview: {name}",
        "zh": "预览：{name}",
        "vi": "Xem trước: {name}",
    },
    "cpk_interact_hint": {
        "en": "Hover dot for details · Click dot to highlight unit · Esc/click empty clears · Drag axes/scroll/dbl-click reset",
        "zh": "悬停查看数值 · 点击散点高亮整机台 · Esc/空白取消 · 拖动坐标轴/滚轮缩放/双击重置",
        "vi": "Rê chuột xem chi tiết · Nhấn điểm để highlight unit · Esc/vùng trống để bỏ · Kéo trục/zoom/nhấp đúp đặt lại",
    },
    "fa_interact_hint": {
        "en": "Hover point for details · Click point to highlight run & station · Esc/click empty clears · Drag axes/scroll/dbl-click reset",
        "zh": "悬停查看数值 · 点击节点高亮曲线与工站 · Esc/空白取消 · 拖动坐标轴/滚轮缩放/双击重置",
        "vi": "Rê chuột xem chi tiết · Nhấn điểm để highlight đường & cột · Esc/vùng trống để bỏ · Kéo trục/zoom/nhấp đúp đặt lại",
    },
}

def tr(key: str, lang: str = DEFAULT_LANGUAGE, **kwargs) -> str:
    """Translate a key into the requested language with English fallback."""
    entry = TRANSLATIONS.get(key)
    if entry is None:
        return key
    template = entry.get(lang) or entry.get("en") or key
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception:
            return template
    return template
