# 页面静态资源

页面渲染时会把本目录的文件拷到 `output/pages/assets/`，HTML 用相对路径引用。

| 文件 | 版本 | 许可 | 用途 |
|---|---|---|---|
| `echarts.min.js` | 5.5.0 | Apache-2.0 | 主图 / 图墙的交互式折线图 |

## 为什么随仓库分发，而不是走 CDN

旧版从 `cdn.jsdelivr.net` 加载。断网、公司网络拦截、或把 HTML 拖进公众号编辑器时，
**页面有内容但图表全空**，而且没有任何报错。这与"报告要能在任何环境下打开"的
原则冲突，因此改为本地资源。

## 升级方式

```bash
curl -sSL -o money/assets/echarts.min.js \
  https://cdn.jsdelivr.net/npm/echarts@<版本>/dist/echarts.min.js
shasum -a 256 money/assets/echarts.min.js   # 记到变更记录里
```

升级后跑 `make daily` 并用离线方式打开页面确认图表正常。
