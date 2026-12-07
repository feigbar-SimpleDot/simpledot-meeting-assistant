# Agent 基础任务数据接口规范

> 适用范围：YouClaw 首页 dashboard 的本地统计
> 目标：各 Agent 服务只提供基础任务数据，宿主端本地完成统计与展示
> 建议版本：`v1`
> 建议路径：`GET /api/v1/dashboard/tasks`

---

## 1. 设计原则

- 各应用服务不直接返回 dashboard 聚合结果。
- 各应用服务只返回基础任务数据。
- 宿主端首页统一基于任务数据做本地统计。
- 为保证统计准确，dashboard 数据源接口不分页。
- 列表页如果需要分页，使用独立的列表接口，不与 dashboard 数据源混用。

---

## 2. 接口定义

### 接口用途

为首页 dashboard 提供某个时间范围内的全量基础任务数据。

### 请求方式

`GET /api/v1/dashboard/tasks`

### Query 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `start_date` | string | 是 | 统计起始日期，格式 `YYYY-MM-DD` |
| `end_date` | string | 是 | 统计结束日期，格式 `YYYY-MM-DD` |
| `status` | string | 否 | 可按状态过滤 |

### 说明

- 该接口用于 dashboard 统计，因此 `items` 必须覆盖查询时间范围内的全量数据。
- 该接口不分页。
- 如需分页列表，请由应用服务单独提供 `GET /api/v1/tasks`。

---

## 3. 响应结构

```json
{
  "items": [
    {
      "task_id": "task_001",
      "title": "销售日报-华东区",
      "status": "completed",
      "description": "每日 18:00 自动汇总并发送",
      "created_date": "2026-04-01",
      "updated_date": "2026-04-01",
      "scheduled_date": "2026-04-01",
      "finished_date": "2026-04-01"
    },
    {
      "task_id": "task_002",
      "title": "销售日报-华南区",
      "status": "failed",
      "description": "每日 18:00 自动汇总并发送",
      "created_date": "2026-04-02",
      "updated_date": "2026-04-02",
      "scheduled_date": "2026-04-02",
      "finished_date": "2026-04-02"
    }
  ]
}
```

---

## 4. 字段说明

### 顶层字段

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `items` | array | 是 | 指定时间范围内的全量任务数据 |

### `items[]`

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `task_id` | string | 是 | 任务唯一 ID |
| `title` | string | 是 | 任务标题 |
| `status` | string | 是 | 任务状态 |
| `description` | string | 否 | 任务描述 |
| `created_date` | string | 是 | 创建日期，格式 `YYYY-MM-DD` |
| `updated_date` | string | 是 | 最近更新日期，格式 `YYYY-MM-DD` |
| `scheduled_date` | string/null | 否 | 计划执行日期 |
| `finished_date` | string/null | 否 | 完成日期 |

---

## 5. 统一状态枚举

建议所有 Agent 统一收敛到以下状态：

- `pending`：待执行
- `running`：执行中
- `completed`：已完成
- `failed`：失败
- `cancelled`：已取消

如果应用内部状态更多，应由服务端先做状态映射，再对外返回统一状态。

---

## 6. 宿主端本地统计规则

首页 dashboard 统一基于 `items` 本地计算：

- 累计任务数：`items.length`
- 已完成数：`status == completed`
- 进行中数：`status == running`
- 失败数：`status == failed`
- 待执行数：`status == pending`

趋势图建议统一口径：

- 新增任务趋势：按 `created_date` 分桶统计
- 完成任务趋势：按 `finished_date` 分桶统计

说明：

- 没有 `scheduled_date` 或 `finished_date` 的应用允许返回 `null`
- 所有日期字段均按应用本地日期返回，不包含时区信息
- 所有日期字段统一精确到天，格式为 `YYYY-MM-DD`

---

## 7. 会议纪要 Agent 示例

```json
{
  "items": [
    {
      "task_id": "550e8400-e29b-41d4-a716-446655440000",
      "title": "季度工作总结会议",
      "status": "completed",
      "description": "自动生成会议纪要",
      "created_date": "2026-04-01",
      "updated_date": "2026-04-01",
      "scheduled_date": null,
      "finished_date": "2026-04-01"
    }
  ]
}
```

---

## 8. 日报助手示例

```json
{
  "items": [
    {
      "task_id": "daily_20260404_huadong",
      "title": "华东销售日报",
      "status": "pending",
      "description": "每日 18:00 自动发送",
      "created_date": "2026-04-04",
      "updated_date": "2026-04-04",
      "scheduled_date": "2026-04-04",
      "finished_date": null
    }
  ]
}
```

---

## 9. 与分页列表接口的关系

首页统计接口与列表接口职责分离：

- `GET /api/v1/dashboard/tasks`：给首页统计用，不分页
- `GET /api/v1/tasks`：给列表页使用，可分页

列表接口不是首页 dashboard 的数据源，避免因为分页导致统计不准确。

---

## 10. 落地要求

- 每个 Agent 服务实现 `GET /api/v1/dashboard/tasks`
- 只返回基础任务数据，不返回 dashboard 聚合值
- 不需要返回 `agent_id`，宿主端通过不同 Agent 的独立 `baseUrl` 区分数据来源
- 宿主端统一完成 dashboard 统计与展示
