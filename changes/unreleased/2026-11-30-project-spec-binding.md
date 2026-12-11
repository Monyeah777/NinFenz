type: fix
note: 多规格项目的创作/交付/批量装配忽略项目绑定的 refs.spec.path，始终读 spec/main.nfspec.json（问答项目显示长文规格与槽位）；改为按绑定路径解析、缺失即报错，三处调用点补传
surface: app/android
