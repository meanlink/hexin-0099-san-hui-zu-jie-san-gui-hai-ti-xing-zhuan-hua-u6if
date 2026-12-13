# 伞回 · 租借伞归还提醒转化

潮港公益借伞合作社有 3 个收伞点和 7 名轮班值守员。收伞机补传票据、提醒通道补报点击时，操作台需要判断归还该计入哪次触达。设备更新后的同一个还伞事件还可能从下午改记到午间。伞回用实际送达、点击、归还及授权状态预测提醒时段的点击率和归还转化率，并允许值守在复核模型与站点条件后留下发送预留。实际发送通道、信用兑付由合作社上游接入，项目提供收件和预留接口。

## 快速使用

```sh
python3 -m app demo
python3 -m unittest -q
python3 -m app seed
python3 -m app call preview-reminders --role operator --body '{"loan":"LOAN-WICK","station":"PIER-PASS","as_of":"2033-05-04T17:00:00+08:00"}'
docker compose up -d --build --wait
```

使用 Python 3.11.2 标准库。SQLite WAL 存储借伞、明确授权、送达、点击、归还、额度和模型快照。Docker 启动 API、JSON 网关、后台模型快照、备份与审计。网关监听配置见 `.env.example`。角色经 `/session` 登录后在 `POST /commands/{operation}` 调用同一命令。

| 账号 | 职责 |
|---|---|
| viewer | 查询不含借伞人身份的分时段点击及转化汇总 |
| operator | 接收租借、曝光、点击和归还票据，查看归因并预留提醒 |
| admin | 审签授权，更新站点临闭与可用状态，开具归还优惠并订正票据 |

演示密码使用 `viewer-demo`、`operator-demo`、`admin-demo`。接口权限和请求幂等见 [HTTP](docs/http.md)；示例 JSON 在 `fixtures/`，规则代码在 `domain/`。许可证见 [LICENSE](LICENSE)。

## 潮港值守记录

1. 09:30，湾市柜借出 BLUE-701，收件单在 `checkouts.json`。
2. 12:20，短信点击先到达，送达时间仍待核实；之后曝光收件确定短信在 12:02 送达。
3. 15:32，另一条提醒已送达，点击回执落在 15:40。
4. 16:14，归还柜先报归还时间，最后一次合格触点获记归还。
5. 17:00，主管对照柜机离线流水，将归还时间订正为 13:00。午间提醒获得转化，下午点击不再给这笔归还记功。
6. 17:01，值守为 LOAN-WICK 复核晚间站点和提醒时段，查看 CTR、CVR 及区间。
7. 17:02，借伞人停止接收提醒。后续查找没有可发送的时段，原来预留的提醒也不得入已送达账。

规则分别见 [归因口径](docs/attribution.md) 和 [提醒时段](docs/reminder-policy.md)。
