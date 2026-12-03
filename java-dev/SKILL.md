---
name: java-dev
description: 按 Guanwei 公司约定编写、重构和审查 Java/Spring Boot 后端代码。当项目使用 guanwei-* Starter、com.guanwei 包名，或用户明确要求遵循 Guanwei 规范时使用；普通 Java 问答、教学、算法题及非 Guanwei 项目不应触发。
metadata:
  version: 1.0.7
  author: TaoGang

---

# Java 开发代码规范

本规范整合 Java 通用实践与 Guanwei 公司约定，适用于能够通过 `guanwei-*` Starter、`com.guanwei` 包名或用户说明识别出的 Guanwei Java 后端项目。

执行规则时，按以下顺序判断：

1. 用户对当前任务的明确要求。
2. 当前项目的 `pom.xml`、父级 BOM、已有代码结构和同模块惯例。
3. 本规范中的公司约定。

开始编写或修改代码前，先检查项目实际技术栈和相邻实现。项目现状与本文版本示例不一致时，以项目实际配置为准，并向用户说明有实质影响的差异。

---

## 规范内容索引

详细规范按主题拆分在以下文件中，原有规范正文保持不变：

- [技术栈](references/1.technology-stack.md)
- [一级军规、FormDTO 与 ViewDTO、统一接口响应及示例](references/2.controller-and-api.md)
- [命名规范](references/3.naming.md)
- [代码格式规范](references/4.code-formatting.md)
- [注释规范](references/5.comments.md)
- [面向对象设计规范](references/6.oo-design.md)
- [并发与线程安全](references/7.concurrency.md)
- [日志规范](references/8.logging.md)
- [代码审查检查清单](references/9.code-review-checklist.md)
- [快速参考](references/10.quick-reference.md)
- [使用 MyBatis-Plus 和 MyBatis-Plus-Join 强制规范 ](references/11.mybatis-plus-style.md)
