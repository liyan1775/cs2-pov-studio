# 地图底图

本目录保存 Mirage、Anubis、Dust II、Inferno、Nuke、Ancient、Vertigo 与 Train 的本地 CS2 雷达。Nuke、Vertigo、Train 包含独立下层图。来源为 [MurkyYT/cs2-map-icons 的雷达目录](https://github.com/MurkyYT/cs2-map-icons/tree/main/images/radars)，上游从官方游戏文件提取图像。游戏素材的权利归各自权利人所有。

原始图片为 1024 × 1024。`geometry/` 保存从各张底图提取的墙体、通道和材质区域，广播镜头放大时用这些轮廓绘制内墙细线、投影和层高。生成入口为 `tools/director-geometry.py`。底图加载期间使用内嵌轮廓，几何资源缺失时回退到原始 PNG。
