# 辙鸣铁史馆·蒸汽客车送风机共振复验

辙鸣铁史馆四人电机维护组用非载客台架给复原车厢送风机划试运转包络。总振幅均值会掩盖不同转速台阶、历史稀疏读数容易被当成合格、空载异常和轴频共振常被记成同一类。交接单分别给维护组、台架复验员和试运转负责人。

## 业务流程

1. 07:40 导出台架批次 hvac-bench-am.csv 并按风机规格归档。
2. 08:00 确认参考批次 ID 和三个转速档，当前测试件保持候查。
3. 08:20 生成每规格及转速台阶的联合密度包络。
4. 08:25 查阅 CE-02 的轴频对齐和高振幅证据。
5. 08:30 给 CE-03 补排两次相同档位复验，CE-05 补参考批次。
6. 08:40 签发试运转和隔离两类交接行，保留版本与复验结果。

按相同转速台阶比较径向振动、峰频相对轴频和分贝；标准化参数只从拟合集得到。在独立台架批次估计高斯混合低密度阈值。先应用台架振动上限和共振门槛，再按参考覆盖划派。包络记录校准分位区间及联合密度门线，仅供模拟试验台复测。

## 启动

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19547/healthz
```

示例配置启用模拟数据，适用于 localhost。API 文档位于
`http://127.0.0.1:19547/docs`。Python 必须为 **3.11.2**。
五个服务使用同一套 Compose，FastAPI 和计算 worker 共用 Python 镜像，
NGINX 提供本机 HTTP 入口，PostgreSQL 保存数据版本、计算和签审，Redis 提供 worker 唤醒与登录限流。

| 角色 | 演示账号 | 操作 |
|---|---|---|
| analyst | analyst@demo.local | 上传 CSV，提交异步计算 |
| reviewer | reviewer@demo.local | 查看审计，复核签发或退回 |
| viewer | viewer@demo.local | 查看数据、结果及签发清单 |

密码均为 `Yangfan-demo-2026`。通过 `POST /api/auth/login` 取得 JWT，
其余业务请求设置 `Authorization: Bearer <token>`。
`docker compose exec -T backend python -m scripts.seed_demo` 可重复初始化演示账号和快照。
独立部署时更新 `JWT_SECRET`、`DB_PASSWORD`，并将 `SEED_DEMO` 设为 `false`。

## 接口

| 流程 | 请求 |
|---|---|
| 读取字段与业务说明 | `GET /api/profile` |
| 读取样本版本和记录 | `GET /api/datasets`、`GET /api/datasets/{dataset_id}/rows` |
| 导入版本 | `POST /api/datasets`，请求体 UTF-8 CSV，头 `Content-Type: text/csv` 与 `X-Dataset-Name` |
| 提交计算 | `POST /api/runs`，JSON 为 `{"dataset_id":"…","options":{}}` |
| 轮询实算和查阅交接清单 | `GET /api/runs/{run_id}`、`GET /api/plans/{run_id}` |
| 记录复核 | `POST /api/plans/{run_id}/review`，JSON 为 `{"decision":"approved","note":"已核对明细"}`，退回用 `returned` |
| 导出已签发的工作清单 | `GET /api/plans/{run_id}/export` |

run 结果含 `items`（每条读数的判读，标注 `fan_id`、`is_first_test`、`first_test_case_id`）
与 `roster`（按首测封存的试运名单，含班次与复测行）；`GET /api/plans/{run_id}` 一并返回 `roster`。

数据导入按内容哈希去重。CSV 须包含下列字段和唯一的 `case_id`。
`cohort` 接受 `history`（参考或训练）和 `candidate`（待计算）。

| 字段 | 类型 |
|---|---|
| `fan_family` | category |
| `bench_batch` | category |
| `rpm` | number |
| `radial_mm_s` | number |
| `peak_hz` | number |
| `sound_dba` | number |

下列可选字段用于封存名单与拆检对账；缺省时 `fan_id` 退回 `case_id`、
`shift_id` 退回 `default`、`test_seq` 退回 0。

| 可选字段 | 类型 | 说明 |
|---|---|---|
| `fan_id` | optional category | 同一台风机的稳定标识，跨批复测同台据此去重 |
| `shift_id` | optional category | 开班/班次标识，拆检统计按首测所在班归组 |
| `test_seq` | optional number | 同台测试次序，最小值为首测 |

### 封存名单与拆检对账口径

- **开班按首测判读封存试运名单**：每台风机（`fan_id`）只取 `test_seq` 最小的首测行判读，
  首测动作为“交台架负责人复核试运”才进名单；同台跨批复测只算一台，复测通过也不新增。
- **首测风机历史读数剔除**：凡参加首测的风机，其 `history` 读数（无论批次）
  都不进入拟合与校准；run 结果的 `excluded_history_rows` 记录剔除数。
- **拆检单先到先采信**：同台第一张拆检单先采信，之后普通拆检单仅留痕。
- **同时相反转未定**：两名检验员在同一 `submitted_at` 提交同台相反结论时，
  该台重新计为 `pending`，已采信结论同时作废，等复核定案。
- **复核定案终局**：`kind=review` 的事件给出终局结论，其后事件全部忽略。
- **晚到归原班**：班次由封存名单中首测所在 `shift_id` 决定，与拆检提交时间无关。
- **故障比例上下界**：分母为该班封存名单台数；下界只计已定故障，
  上界把未定（含一张单都没到的 `unknown_fan`）也视为可能故障。

| 拆检流程 | 请求 |
|---|---|
| 提交拆检单/复核（批量 ≤100，`kind` 为 `inspection` 或 `review`） | `POST /api/runs/{run_id}/inspections` |
| 查阅拆检事件流 | `GET /api/runs/{run_id}/inspections` |
| 每台状态与分班故障比例上下界 | `GET /api/runs/{run_id}/inspection-stats` |

拆检事件体：`event_id`（同 run 唯一）、`fan_id`（须在封存名单内）、`kind`、
`verdict`（`fault`/`ok`）、`inspector`、带时区的 `submitted_at`、可选 `note`。
复核定案（`review`）仅 reviewer 可提交。

## 模型参数

- `tail_fraction` 校准尾部分位 0.03 至 0.30，默认 0.10

计算状态为 `queued`、`running`、`succeeded`、`failed`。
计算失败通过 run 的 `error` 返回，修正输入后可提交新 run。
种子由 `backend/src/business/demo.py` 生成，模型拟合与业务分流位于 `backend/src/business/`。
底层 API、存储和签审在 `backend/src/`，镜像启动与演示数据初始化位于 `backend/`。
本地开发可在 `backend/` 下安装 `requirements.txt`，设置 Compose 中的四个连接及认证变量并运行
`uvicorn src.main:app` 和 `python -m src.worker`。

停止栈用 `docker compose down`。项目采用 [MIT](LICENSE)。

## 测试

```sh
cd backend && python3 -I -m pytest tests/ -q
```

纯业务对账与名单逻辑（`src/business/`）、CSV 可选列、接口契约以及基于内存
SQLite + 依赖覆盖的接口级流程（落账→同时相反转未定→复核定案→上下界）均在 `backend/tests/`。
