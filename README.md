# ai-practice-notes

对外技术文章与配套代码：数据安全、AI 工程实践。每篇文章一个目录，文章正文在该目录的 README.md，代码均为最小可跑示例，`data/` 下均为仿真数据。

## 目录

| 文章 | 主题 | 更新日期 |
|---|---|---|
| [01-data-egress-two-stage](01-data-egress-two-stage/) | 不让私有数据离开本地，也能用上大模型：一套数据出域安全管道的最小实现 | 2026-12-07 |
| [02-masking-without-blindness](02-masking-without-blindness/) | 蒙版不失明：实体画像卡补偿 + 本地事实库抓 AI 幻觉 | 2026-12-07 |
| [03-deployment-topology](03-deployment-topology/) | 同一套核心，单机与团队服务器两种部署：可插拔架构与唯一通道 | 2026-12-07 |

## 说明

- 每篇文章一个目录：`README.md`（文章本体）+ `code/`（最小可跑代码）+ `data/`（仿真数据）
- 本仓库不实现任何加密算法：涉及哈希/加密处均为可插拔接口 + 行业标准默认实现（HMAC-SHA256 / AES-GCM / TLS，可换 SM3 / SM4-GCM），算法选型由部署方自定
- 示例数据均为仿真数据，不含任何真实业务信息

## License

MIT
