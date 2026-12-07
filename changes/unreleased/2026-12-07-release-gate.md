type: feat
note: 发布门禁 release_gate.py：校验产物 size/sha256 + apksigner/jarsigner/Get-AuthenticodeSignature；未签名默认 exit 1，--allow-unsigned 仅内部 RC；AAB 英文 locale 防 unsigned 误判；2 条测试。
surface: app
