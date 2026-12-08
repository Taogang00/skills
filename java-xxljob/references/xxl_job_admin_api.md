# XXL-JOB 2.2 Admin HTTP 接口参考

本文件记录 `register_jobs.py` 依赖的 Admin 端接口，依据 `xxl-job/2.2/xxl-job-admin` 源码整理。
路径均相对于 admin 的 context-path（本项目为 `/xxl-job-admin`）。

## 认证

- `POST /login`
  - 表单参数：`userName`、`password`、`ifRemember`（`on` 表示记住登录）
  - 成功返回 `ReturnT`，`code=200`
  - 登录态通过 Cookie `XXL_JOB_LOGIN_IDENTITY` 维持；脚本使用 `http.cookiejar.CookieJar` 自动保存
  - 未登录访问管理接口会返回登录页 HTML，而不是 JSON；脚本遇到 HTML 会给出明确提示

- 所有业务接口返回 `ReturnT`：`{"code": 200, "msg": null, "content": ...}`；`code != 200` 即失败。

## 执行器（JobGroup）

- `POST /jobgroup/pageList`
  - 参数：`start=0`、`length=100`、`appname`、`title`
  - 返回：`{"recordsTotal": n, "recordsFiltered": n, "data": [XxlJobGroup]}`
  - 脚本在返回列表中按 `appname` 精确匹配，避免模糊查询误判

- `POST /jobgroup/save`
  - 参数：`appname`、`title`、`addressType=0`（自动注册）、`addressList=`（空）
  - `appname` 长度必须为 4~64；`title` 不能为空
  - `addressType=0` 时无需提供地址；执行器进程启动后通过 `/api/registry` 自动上报地址

## 任务（JobInfo）

- `POST /jobinfo/pageList`
  - 参数：`start=0`、`length=100`、`jobGroup`、`triggerStatus=-1`、`jobDesc=`、`executorHandler`、`author=`
  - `triggerStatus=-1` 表示不过滤调度状态
  - 脚本按 `executorHandler` 精确匹配判断任务是否已存在

- `POST /jobinfo/nextTriggerTime`
  - 参数：`cron`
  - 用于创建前用 Admin 自身的 CronExpression 校验表达式；非法 cron 返回 `code=500`

- `POST /jobinfo/add`
  - 必填/常用参数：
    - `jobGroup`：执行器 id
    - `jobCron`：Quartz 风格 cron，例如 `0 0/5 * * * ?`
    - `jobDesc`、`author`：不能为空
    - `executorRouteStrategy`：`FIRST`（合法值见 `ExecutorRouteStrategyEnum`）
    - `executorHandler`：`@XxlJob` 注解值，`glueType=BEAN` 时必填
    - `executorBlockStrategy`：`SERIAL_EXECUTION`（合法值：`SERIAL_EXECUTION`、`DISCARD_LATER`、`COVER_EARLY`）
    - `executorTimeout=0`、`executorFailRetryCount=0`
    - `glueType=BEAN`、`glueSource=`、`glueRemark=`、`childJobId=`
    - 不要传 `glueUpdatetime`（Date 类型，空字符串会导致 400；Admin 的 `add` 会自动赋值）
    - `triggerStatus`：0=停止，1=运行；脚本默认 0，只有显式 `--start` 才传 1
  - 成功时 `content` 为新任务 id（字符串）

## 枚举取值

- `GlueTypeEnum`：`BEAN`、`GLUE_GROOVY`、`GLUE_SHELL`、`GLUE_PYTHON`、`GLUE_PHP`、`GLUE_NODEJS`、`GLUE_POWERSHELL`
- `ExecutorRouteStrategyEnum`：`FIRST`、`LAST`、`ROUND`、`RANDOM`、`CONSISTENT_HASH`、`LEAST_FREQUENTLY_USED`、`LEAST_RECENTLY_USED`、`FAILOVER`、`BUSYOVER`、`SHARDING_BROADCAST`
- `ExecutorBlockStrategyEnum`：`SERIAL_EXECUTION`、`DISCARD_LATER`、`COVER_EARLY`

## 注意事项

1. Admin 登录用户名/密码必须在每次使用时向用户索取，禁止读取系统环境变量、写入 skill/脚本或仓库配置，也禁止复用上次会话的密码。
2. 本 skill 只创建 Admin 端执行器分组和任务定义，不启动 executor 进程；任务要真正调度，需要 executor 正常启动并自动注册。
3. 判断存在以 `appname`（执行器）和 `executorHandler`（任务）为幂等键；已存在的对象不会被修改或重启。
4. `jobinfo/add` 的 `triggerStatus=0` 表示新建后保持停止，避免脚本执行后立即触发业务。
5. `xxl_job_group.title` 是 `varchar(12)`，执行器显示名超过 12 字符会写入失败。
6. `glueUpdatetime` 是 `Date` 类型，传空字符串会导致 HTTP 400；创建任务时不要传，Admin 的 `add` 会自动赋值。
