# 设计文档索引

本目录是**当前实现与现行契约**的设计文档集合；历史决策、已完成方案与实施记录
在 [01-finished](../01-finished/)，未完成/长期方案在 [02-plan](../02-plan/)，
取舍记录在 [adr](../adr/)。

## 架构与流程

- [yh 架构设计](yh-架构设计.md)：分层、依赖矩阵、阶段契约、迁移路线
- [模块职责（当前实现）](yh-模块职责-当前实现.md)：逐模块职责、Agent 路由表、预算
- [编译流程（当前实现）](yh-编译流程-当前实现.md)：`yh build` 逐阶段对照
- [编译流程图](yh-编译流程图.md)
- [编译诊断规范](yh-编译诊断规范.md)
- [编码规范](yh-编码规范.md)

## 语言与前端

- [语义边界 0.0.1](00-语义边界-0.0.1.md)
- [模块与项目管理设计](yh-模块与项目管理设计.md)
- [模块私有类型设计](yh-模块私有类型设计.md)
- [属性系统与 C 互操作](yh-属性系统与C互操作.md)
- [字符串插值设计](yh-字符串插值设计.md)
- [受检到 LLVM 能力矩阵](yh-受检到LLVM能力矩阵.md)

## 后端、ABI 与平台

- [LLVM 后端替换设计](yh-LLVM后端替换设计.md)
- [LLVM 语义与 ABI 契约](yh-LLVM语义与ABI契约.md)
- [LLVM 目标身份设计](yh-LLVM目标身份设计.md)
- [macOS LLVM 后端接入](yh-macOS-LLVM后端接入设计.md)
- [Windows LLVM 后端设计](yh-Windows-LLVM后端设计.md)
- [Darwin 交叉编译遗留边界](yh-Darwin交叉编译遗留边界.md)

## 缓存、构建与工具

- [缓存设计](yh-缓存设计.md)
- [缓存键审计](yh-缓存键审计.md)
- [project.toml 清单设计](yh-project.toml-清单设计.md)
- [CLI 与 argparse 差异](yh-cli与argparse差异.md)
- [代码流程图工具](yh-工具-代码流程图.md)
- [性能回归判定与噪声校准](yh-性能回归判定与噪声校准.md)

## 标准库

- [标准库设计](yh-标准库设计.md)
- [CLI 标准库设计](yh-cli标准库设计.md)
- [JSON 标准库设计](yh-JSON标准库设计.md)
- [TOML 标准库设计](yh-TOML标准库设计.md)
- [string 标准库设计](yh-string标准库设计.md)
- [list 标准库设计](yh-list标准库设计.md)
- [fmt 标准库设计](yh-fmt标准库设计.md)
- [io 标准库设计](yh-io标准库设计.md)
- [memory 标准库设计](yh-memory标准库设计.md)
- [os 与 sys 标准库设计](yh-os与sys标准库设计.md)
- [sys 系统调用封装](yh-sys系统调用封装设计.md)
- [http 标准库设计](yh-http标准库设计.md)
- [多线程标准库设计](yh-多线程标准库设计.md)
- [test 测试布局与运行约定](yh-test测试布局与运行约定.md)

> 链接门禁：`just docs-check`（只检查当前文档集合，不要求历史归档可达）。
