# P2.1 与 P2.2 已实施，待总设计师审查

保留 [P1 验收基线](P1_ACCEPTANCE_REPORT.md) 与 simulate。当前实现见 [验收报告](P2_1_P2_2_ACCEPTANCE_REPORT.md)。在根目录激活环境后执行 `python -m eden life --days 7 --seed 1` 可独立复验。默认离线，未引入模型客户端。

- 引擎支持一次性许可、在途凭据、分支恢复、个人计划、活动积分、同批裁决和有来源的个人经历。旧版存档明确拒绝。详见 [架构](ARCHITECTURE.md) 与 [存储](DATABASE.md)。
- [HTTP](API.md) 与 [WebSocket](PROTOCOL.md) 保持 v1。观察端和个人输入有不同的可见范围。公开生理字段使用固定兼容值。
- 停在 P2.2。提醒仅可从引擎测试入口注入。未实现邀请、同意、对话、合作、正式关系评分、模型、计费或 Cocos 场景。
