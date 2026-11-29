# 赛事编排协作台

赛事经理、裁判组和参赛队伍协同编排赛程、登记比赛成绩、处理争议申诉并生成最终排名。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/AwardView.vue          赛事收尾颁奖（批次/印房/回执/颁发）
│   ├── src/data/modules.ts              20个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/award.py     赛事收尾颁奖接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/award.py    批次/印件/开印工单/回执/颁发办理
│   ├── app/services/base.py     共享服务骨架
│   ├── app/seed_award.py        夏季赛/冬季赛收尾示例数据
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 赛事管理 | `event` | 赛事 | 赛事名称、赛事类型、主办单位 |
| 参赛队伍 | `team` | 队伍 | 队伍名称、队长姓名、成员数量 |
| 赛程编排 | `schedule` | 赛程单 | 关联赛事、轮次、比赛日期 |
| 成绩登记 | `score` | 成绩单 | 关联赛程、队伍名称、得分项 |
| 排名统计 | `ranking` | 排名单 | 关联赛事、队伍名称、总积分 |
| 争议申诉 | `protest` | 申诉单 | 申诉队伍、关联赛程、申诉理由 |
| 场地管理 | `venue` | 场地 | 场地名称、场地类型、容纳人数 |
| 裁判管理 | `referee` | 裁判 | 裁判姓名、裁判级别、擅长项目 |
| 器材管理 | `equipment` | 器材 | 器材名称、规格型号、持用数量 |
| 志愿者管理 | `volunteer` | 志愿者 | 姓名、性别、联系电话 |
| 媒体管理 | `media` | 媒体申请 | 媒体名称、采访类型、申请日期 |
| 直播管理 | `broadcast` | 直播单 | 关联赛程、直播平台、解说人员 |
| 开闭幕式 | `ceremony` | 仪式单 | 仪式类型、举办日期、举办场地 |
| 兴奋剂检测 | `doping` | 检测单 | 受检队伍、受检人员、检测项目 |
| 医疗保障 | `medical` | 医疗记录 | 患者姓名、所属队伍、伤病类型 |
| 安保管理 | `security` | 安保单 | 安保区域、安保人员、执勤时段 |
| 票务管理 | `ticket` | 票务单 | 关联场地、票种类型、发行数量 |
| 赞助商管理 | `sponsor` | 赞助单 | 赞助商名称、赞助金额、赞助形式 |
| 队伍报到 | `team_checkin` | 报到单 | 队伍名称、报到日期、报到人员 |
| 证书制作 | `certificate` | 证书单 | 获奖队伍、证书类型、颁发日期 |

## 赛事收尾颁奖

赛事收尾颁奖是独立入口（前端 `/award`，后端 `/api/award/*`），把“已确认排名 → 闭幕批量制证 →
印房开印 → 颁奖处理回执 → 登记颁发”串成一条可续办的链路：

1. **多选同届奖项一次提交**：只接受同一届赛事的“已确认”排名；跨赛事或未确认排名直接拦下。
   同一名次有多条历史确认排名时，按届送制证会取最新确认的一条。
2. **重开批次逐条核对**：返回 `重开核对`，分成“更正 / 既成印件 / 待办理 / 可登记颁发”四组。
   每条印件都带 `变更类型`、`排名快照`、`处理回次/交付回次` 和所属开印工单。
3. **印件与工单**：每份奖项对应一张开印工单。停印和完成原工单互斥；未出纸的停印工单可复用给
   下一项；已出纸的旧件登记为“待交回废件”，交回后工单状态变为“废件已交回”。
   `是否还需出印`、`可复用`、`复用去向`、`废件` 都可以从原工单直接查到。
4. **更正冠军**：未出纸 → 旧工单停印并复用给更正后的印件；已出纸 → 旧工单保留废件数量，
   新印件从新工单继续。旧印件和旧证书都标记为当前无效，不进入待发放。
5. **颁奖处理回执**：每次提交/办理/失败/更正都会生成一个回次快照，旧回条不随续办改写，
   逐条列出已交付 / 待复核 / 未办理。失败件可以由续办重试，重试会从新工单续接。
6. **登记颁发**：必须关联到把该奖项列为“已交付”的回执，且同一届赛事的冠军证只允许一份
   在颁发窗口领件；被更正作废的印件和证书不能再颁发。

主要接口（详见 `backend/app/routers/award.py`）：

| 接口 | 用途 |
| --- | --- |
| `POST /api/award/batches` | 多选同届已确认奖项提交制证 |
| `GET /api/award/batches/{id}` | 重开批次：印件、重开核对、最新回执 |
| `POST /api/award/batches/{id}/process` | 续办/重试未交付印件 |
| `POST /api/award/batches/{id}/correct` | 更正奖项（逐条区分停印复用/既成废件） |
| `GET /api/award/batches/{id}/receipts` | 按回次查看颁奖处理回执 |
| `GET /api/award/orders/{id}` | 印房查工单：是否还需出印、可复用、废件交回 |
| `POST /api/award/orders/{id}/stop｜complete｜return-waste` | 停印、完成出印、交回废件 |
| `GET /api/award/pending-issues` | 颁发窗口：当前可领件与唯一冠军证 |
| `POST /api/award/items/{id}/issue` | 登记颁发（校验收支回执关联） |

示例数据（`backend/app/seed_award.py`）：`2026夏季运动会` 有 3 条已确认排名（甲/丙/丁）和
1 条未确认排名、1 条迟到的冠军更正排名（乙队）；`2026冬季运动会` 用于验证跨赛事拦截。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由；
  赛事收尾颁奖使用独立的 `AwardView.vue`，状态流转同样只落在后端服务。
- 后端各业务模块位于 `backend/app/services/`，业务字段及动作由各服务声明。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
- 颁奖内部运行表（批次、印件、回执、开印工单、颁发记录）由 `app/store.py` 的
  `INTERNAL_MODULES` 排除在业务模块列表之外，只通过 `/api/award/*` 读写。
