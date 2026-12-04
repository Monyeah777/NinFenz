type: feat
surface: app/quality
note: B7 质量面板编辑防抖——面板打开时正文变化后等 800ms 自动重查（LaunchedEffect 以 blocks 为 key，变化即取消上一次等待），替换原先「只在打开面板/换风格时检查一次」
