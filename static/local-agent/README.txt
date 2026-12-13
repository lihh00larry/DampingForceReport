本地加密 Excel 解密助手

1. 将 agent.ps1 与 start-agent.cmd 放在同一个文件夹。
2. 双击 start-agent.cmd，保持窗口打开。
3. 页面检测到文件头 87 7D 1C 时，会通过 http://127.0.0.1:5123
   调用本机 Excel 或 WPS 解密后再读取。
4. 需要 Windows 10/11，并安装 Microsoft Excel 或 WPS 表格。
5. 助手只监听 127.0.0.1，不对局域网或互联网开放。

关闭窗口或按 Ctrl+C 停止。
