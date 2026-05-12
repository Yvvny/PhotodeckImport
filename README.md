# PhotodeckImport

独立脚本：从 Gmail `Photodeck Other` 读取订单邮件，解析 PID + 图片名。输出结构为 `PID/orders/ORDER_NO/`（照片+PDF），并在 `PID/orders/` 下维护汇总 Excel。成功邮件会移动到 `Photodeck picked`。

## 运行方式

### CLI
```bash
python run_photodeck_import.py --max-messages 10
```

### UI
```bash
python run_photodeck_ui.py
```

UI 功能：
- 设置 Source/Destination Label、Gmail Query、Photo Root
- 设置 `Limit messages`
- 控制是否启用移动标签
- 实时显示日志 + 显示本次摘要/失败详情

## 默认行为
- Source label: `Photodeck Other`
- Destination label: `Photodeck picked`
- 搜索根目录: `T:\DAMY`
- 输出目录名: `orders`
- Excel 文件名: `orders_summary.xlsx`

## 环境变量（可选）
- `PHOTODECK_ROOT`：照片根目录（默认 `T:\DAMY`）
- `PHOTODECK_SOURCE_LABEL`：来源 label
- `PHOTODECK_DEST_LABEL`：成功后移动到的 label
- `PHOTODECK_GMAIL_QUERY`：Gmail 额外查询条件（可空）
- `PHOTODECK_ENABLE_MOVING`：`true/false`
- `PHOTODECK_ORDERS_DIR`：输出目录名（默认 `orders`）
- `PHOTODECK_ORDERS_EXCEL`：汇总 Excel 文件名（默认 `orders_summary.xlsx`）
- `PHOTODECK_PID_UI`：PID/ORDER 异常时是否弹人工处理窗口（默认 `true`）
- `PHOTODECK_PID_INDEX_CACHE`：是否启用 PID 索引缓存（默认 `true`）
- `PHOTODECK_PID_INDEX_TTL_HOURS`：PID 索引缓存有效小时数（默认 `24`）
- `PHOTODECK_IMPORT_DATA_DIR`：`token.json`/`credentials.json`/`run.log` 存放目录

## 凭证
把 `credentials.json` 放在项目根目录（或 `PHOTODECK_IMPORT_DATA_DIR` 指定目录）。首次运行会弹 OAuth 登录并生成 `token.json`。

## 打包 EXE（给其他电脑）

### 本机打包
```bat
build_exe.bat
```

### 产物
- `dist\PhotodeckImportUI.exe`

### 在其他电脑运行
1. 拷贝 `PhotodeckImportUI.exe` 到目标电脑（建议和一个独立文件夹一起）。
2. 把 `credentials.json` 放到 EXE 同目录。
3. 首次运行完成 Gmail 授权后会自动生成 `token.json`。

## 速度说明
- 首次运行会构建 PID 索引，可能较慢（尤其 `T:` 网络盘）。
- 索引文件保存在 `PHOTODECK_IMPORT_DATA_DIR` 下的 `pid_index.json`，后续运行会显著加速。

## 人工处理窗口
- 当 `ORDER ID` 缺失时，会弹出 PDF 预览窗口，支持：
  - `Cancel`
  - `No Parse, Move Only`
- 当 `PID` 找不到时，会弹出 PDF + 文件夹选择窗口，支持：
  - `Cancel`
  - `No Parse, Move Only`
  - `Use Selected Folder As PID`


## EXE Notes
- Playwright Chromium is not bundled in the current EXE build.
- If Chromium renderer is unavailable on target machine, app falls back to WeasyPrint/ReportLab for PDF output.
