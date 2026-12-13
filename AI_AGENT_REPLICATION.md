# AI Agent 复刻交付说明

这个压缩包是“阻尼力可视化工具 Web”源码交付包，目标是让另一个 AI Agent 在没有原工作区的情况下，复刻程序的结构、页面和核心行为。

## AI Agent 的任务

1. 将压缩包完整解压，不要只复制 HTML。
2. 阅读 `README.md`、`部署说明.md` 和本文件。
3. 保留当前目录结构、中文文件名、模板、静态资源和 `damping_batch` 子系统。
4. 不要使用额外框架重写，也不要删除现有兼容和回归测试。
5. 安装依赖、运行全部可用测试，再启动服务验证首页和模块选择页。
6. 最终结果应能通过 Flask/Waitress 在 Windows 上运行，并保留现有离线分析模块。

## 技术与入口

- 主应用：`app.py`，Flask，开发地址默认为 `http://127.0.0.1:5000`
- 生产启动：`python -m waitress --listen=127.0.0.1:8000 --threads=4 app:app`
- 主依赖：`requirements-server.txt`
- 推荐 Python：3.12；最低支持见 `部署说明.md`
- 内置模块：MTS、思奇、产线 CSV、PQ、产线 Excel、阻尼力批次分析
- 离线构建入口：`build_offline.py`、`build_production.py`
- 批次分析集成：`portable_analyzer_bridge.py` 与 `damping_batch\`
- 版本号：`version.py`

## 安装与启动

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-server.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe app.py
```

桌面批次分析额外依赖记录在 `damping_batch\requirements.txt`，仅在需要独立运行该子程序时安装。

## 验证

```powershell
python -m unittest test_package_release.py
python -m unittest test_offline.py test_pq_module.py test_production.py
python -m unittest test_batch_integration.py test_siqi_report.py
node test_offline_model.js
node test_offline_excel.js
node test_production_model.js
node test_local_decrypt.js
```

验收标准：

- 所有测试通过。
- `/` 能显示模块选择页。
- 各模块可按现有 `README.md` 中描述进入。
- 压缩包中不存在 `.venv`、用户数据、锁定 Excel 或真实生产密钥。
- 修改后可运行 `package.cmd` 重新打包。

## 完整性说明

压缩包根目录的 `MANIFEST.sha256.json` 列出交付文件、大小和 SHA-256。它只描述源码交付内容，不包含业务数据。

本包有意排除：

- `.venv`、缓存和历史发布包
- 原始 Excel、`data` 目录及已嵌入业务数据的私有报告
- 服务器日志、浏览器工作区和生产环境变量
- 真实 `SECRET_KEY`

如果需要演示数据或私有报告，应由原作者单独、安全地提供，不要从本包推测或伪造。
