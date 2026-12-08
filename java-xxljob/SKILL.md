---
name: java-xxljob
description: 将 Java 项目中的 @XxlJob 任务幂等注册到 XXL-JOB 2.2 Admin：先按 appname 检查并创建执行器，再按 handler 检查并创建任务。当用户要求“把 job 注册到 xxl-job admin”“初始化执行器和定时任务”“检查 admin 是否已有任务并补建”等场景时使用本 skill。
metadata:
  version: 1.0.2
  author: TaoGang
---

# XXL-JOB Admin 执行器与任务注册

当前版本：`1.0.2`

## 用途

扫描 Java 源码中的 `@XxlJob("handler")` 定义，读取任务模块的 `application*.properties` 获取执行器 appname 与 Admin 地址，然后通过 XXL-JOB 2.2 Admin 的 HTTP 接口完成幂等注册：

1. 登录 Admin（用户名/密码由使用者提供，不落盘）。
2. 按 `appname` 查询执行器；不存在则创建自动注册型执行器。
3. 按 `executorHandler` 查询任务；不存在则创建 BEAN 类型任务。
4. 新建任务默认保持停止状态，避免脚本执行后立即调度。

## 何时使用

- 新环境初始化：需要把本项目的定时任务批量写入 XXL-JOB Admin。
- 新增/补齐任务：不确定 Admin 上是否已存在执行器或任务，要求“有就跳过、没有就创建”。
- 不允许直接改 Admin 数据库，只能通过 Admin 接口操作时。

## 前置条件

- Python 3.9+（本机为 3.12）。
- XXL-JOB Admin 可访问，且提供的账号有执行器与任务管理权限。
- 每次使用本 skill 时，先向用户询问本次要注册的 XXL-JOB Admin 用户名和密码；不同环境密码可能不同，禁止读取或复用系统环境变量中的凭据。拿到后通过 `--username` / `--password` 传给脚本，用完后不写入任何文件。
- 任务源码目录中包含 `@XxlJob` 注解；任务启动类使用 `guanwei.xxljob.executor.appname` 与 `guanwei.xxljob.admin.addresses` 配置。

## 工作流程

### 1. 先 dry-run 确认扫描结果

不要跳过这一步。dry-run 不连接 Admin，只打印识别到的执行器、任务、cron 和描述。

```bash
python "D:\github\skills\java-xxljob\scripts\register_jobs.py" --dry-run --job-dir "D:\gogs\dev4\yzsp-parking\2.src\yzsp-parking-mall-job\src\main\java\com\guanwei\parking\mall\job" --resources "D:\gogs\dev4\yzsp-parking\2.src\yzsp-parking-mall-job\src\main\resources"
```

检查输出中的任务数量、handler 名称、cron 是否符合类注释里的调度频率。

### 2. 向用户索取凭据并执行注册

先向用户询问本次要使用的 XXL-JOB Admin 用户名和密码。不同环境密码可能不同，不要读取或复用系统环境变量，也不要沿用上一次会话的密码。拿到凭据后执行：

```cmd
python "D:\github\skills\java-xxljob\scripts\register_jobs.py" --job-dir "D:\gogs\dev4\yzsp-parking\2.src\yzsp-parking-mall-job\src\main\java\com\guanwei\parking\mall\job" --resources "D:\gogs\dev4\yzsp-parking\2.src\yzsp-parking-mall-job\src\main\resources" --username 用户提供的账号 --password "用户提供的密码"
```

若未传 `--username` / `--password`，脚本会在交互终端提示输入；非交互环境下会直接报错退出，不会读取环境变量。

脚本会输出每个执行器/任务是“已存在跳过”还是“已创建”，并在最后汇总新建、跳过、失败数量。存在失败时退出码为 2。

### 3. 可选参数

- `--admin-url`：覆盖配置中的 Admin 地址；支持逗号分隔多个地址，逐个尝试登录。
- `--appname`：覆盖执行器 appname；配置里出现未解析的 `${...}` 时必须指定。
- `--executor-title`：新建执行器显示名称，最长 12 字符；默认取 appname 前 12 字符。
- `--profile`：读取 `application-{profile}.properties`，默认 `dev`。
- `--job-defaults`：指定 cron 默认值 JSON，默认使用 skill 内的 `assets/job-defaults.json`。
- `--start`：新建任务后立即启动；不加则新建任务保持停止状态。
- `--timeout`：HTTP 超时秒数，默认 15。

## 新增任务时如何维护

1. 在 Java 类中按现有风格添加 `@XxlJob("xxxJob")`，类注释写清楚调度频率，例如“每 5 分钟”或“每天 16:00”。
2. 在 `assets/job-defaults.json` 中增加同名 key 与 cron。cron 采用 Quartz 6/7 位格式，例如 `0 0/5 * * * ?`、`0 0 16 * * ?`。
3. 先跑 `--dry-run`，确认新任务被识别且 cron 正确，再执行注册。

脚本会优先使用 `job-defaults.json` 的 cron；文件中没有时，会尝试从类注释里的“每 N 分钟 / 每天 HH:mm”推导；两者都没有则报错并停止，避免创建调度错误的任务。

## 重要约束

- 只创建不存在的对象；已存在的执行器和任务不做更新、不重启，也不覆盖 Admin 上人工调整过的 cron/参数。
- 幂等键：执行器用 `appname`，任务用 `executorHandler`（限定在目标执行器内）。
- 注册的是 Admin 端“执行器分组”和“任务定义”；任务真正调度依赖 executor 进程启动并自动注册地址。
- 任务类型固定为 `BEAN`，路由策略 `FIRST`，阻塞策略 `SERIAL_EXECUTION`，超时 0，失败重试 0，任务参数为空。
- 执行器 `title` 对应数据库 `varchar(12)`，超长会写入失败；`glueUpdatetime` 不传，由 Admin 自动赋值。
- 禁止把 Admin 用户名、密码、数据库口令或 accessToken 写入 skill、脚本或仓库文件。

## 资源

- `scripts/register_jobs.py`：扫描源码、解析配置、登录 Admin、执行幂等注册的主脚本。
- `assets/job-defaults.json`：当前 10 个任务的 cron 默认值。
- `references/xxl_job_admin_api.md`：Admin 接口、参数、枚举值与注意事项；排查接口报错或改造脚本时读取。
