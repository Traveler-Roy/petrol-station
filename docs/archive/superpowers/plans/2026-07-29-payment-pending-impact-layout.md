# 收款明细待补录影响列排版 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让收款明细中待补录数据的影响说明完整显示，不再挤在狭窄单元格中。

**Architecture:** 在 `reports.py` 中只调整待补录区域：表头与各说明行将 C:J 合并，顶层单元格使用自动换行和按字数计算的行高。现有收款表其余区域不改变。

**Tech Stack:** Python、openpyxl、pytest。

---

### Task 1: 写入并验证失败的工作簿布局测试

**Files:**
- Modify: `tests/test_reports.py`

- [ ] **Step 1: 新增断言**

```python
merged = {str(cell_range) for cell_range in payment_sheet.merged_cells.ranges}
assert "C29:J29" in merged
assert "C30:J30" in merged
assert payment_sheet["C30"].alignment.wrap_text is True
assert payment_sheet.row_dimensions[33].height >= 60
```

- [ ] **Step 2: 验证失败**

Run: `.venv-check/bin/python -m pytest tests/test_reports.py::test_reports_use_designed_layout_without_fake_blanks -q`

Expected: FAIL，因为当前待补录表没有 C:J 合并。

### Task 2: 合并影响列并设置可读行高

**Files:**
- Modify: `src/petrol_station_app/reports.py:817-835`

- [ ] **Step 1: 为待补录表头与说明行合并 C:J**

```python
ws.merge_cells(start_row=pending_start + 1, start_column=3, end_row=pending_start + 1, end_column=10)
for row in range(pending_start + 2, pending_start + 6):
    ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=10)
    ws.cell(row, 3).alignment = Alignment(wrap_text=True, vertical="center")
```

- [ ] **Step 2: 按说明长度设置行高**

```python
impact = str(ws.cell(row, 3).value or "")
display_width = sum(2 if ord(char) > 127 else 1 for char in impact)
lines = max(1, -(-display_width // 72))
ws.row_dimensions[row].height = max(32, lines * 18 + 10)
```

- [ ] **Step 3: 验证测试通过**

Run: `.venv-check/bin/python -m pytest tests/test_reports.py -q`

Expected: PASS。

### Task 3: 回归并更新交付包

**Files:**
- Modify: `src/petrol_station_app/build_info.py`
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `deliverable/Windows7使用说明.txt`
- Modify: `docs/Windows7兼容性测试记录-2026-07-23.md`

- [ ] **Step 1: 运行完整测试**

Run: `.venv-check/bin/python -m pytest -q`

Expected: PASS。

- [ ] **Step 2: 更新版本标识并重建 PE32 EXE**

Run: `/mnt/c/Python38-32/python.exe '\\wsl.localhost\Ubuntu-24.04\home\roy\petrol-station\tools\build_win7_local_output.py'`

Expected: 输出 PE32 / Intel 80386 EXE。

- [ ] **Step 3: 用哈希一致性确认共享目录已更新**

Run: `sha256sum deliverable/PetrolStationApp-Win7-x86.exe /mnt/c/Users/Roy/Desktop/ps-win7/PetrolStationApp-Win7-x86.exe`

Expected: 两行哈希相同。
