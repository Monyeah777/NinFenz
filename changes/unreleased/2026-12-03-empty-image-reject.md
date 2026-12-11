type: fix
surface: app/assets
note: 空字节图片素材拒绝内嵌——此前会生成 ![](data:…;base64,) 这类解析不回来的坏 markdown
