type: feat
surface: app/find
note: A12 跨草稿命中跳到并定位到块——Detail.Editor 带可选 blockId（编解码/路由往返有测试），编辑器在草稿加载出 blocks 后把块挂到 scrollTarget，复用既有滚动机制；blockId 为空或块不存在时不滚、不报错
