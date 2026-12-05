# OpenShift AI GPU Showroom 同集群部署

在现有 OpenShift 集群上用一台专用 CPU worker 模拟 NVIDIA GB200 NVL 整卡和 MIG。实验包含 GPU Configuration、GPU Booking、两个实验项目，以及五个模块的工作负载。集群已有的 NVIDIA GPU Operator 继续管理物理 GPU。

验收环境为 OpenShift `4.22.22`、OpenShift AI `3.5.4` 和 Red Hat build of Kueue Operator `1.5.1`。实验节点使用 `linux/amd64`，Booking 和 Workbench 需要可用的持久存储。默认从公开 Quay 仓库按摘要拉取 9 个实验镜像。Module 3 的 PyTorch CUDA Workbench 和认证容器由目标 OpenShift AI 的产品镜像源提供。 [镜像清单](config/分享与镜像清单.md) · [Quay 镜像标签](https://quay.io/repository/rh-demos/kueue-fakegpu?tab=tags)

## 部署

管理员先准备一台空闲的专用 CPU worker，并在终端准备 `oc`、`helm`、`git`、`jq`、Bash 和装有 PyYAML 的 Python 3。

```bash
UPSTREAM=$(bash ./prepare-upstream.sh) &&
  export LAB_DIR="$PWD/config" UPSTREAM
```

从仓库根目录执行。脚本取回验收使用的上游 Chart 固定提交。随后在部署手册填写目标集群的 `oc` 上下文、专用节点名称、实验账号和存储类。先运行只读预检，再按顺序部署 Fake GPU、实验队列、GPU Configuration 和 GPU Booking。五个模块使用 GB200 NVL 模式。 [部署与验证](config/部署与验证.md#设置实验命令环境)

| 名称 | 用途 |
| --- | --- |
| `config/queues.yaml`、`config/queues-mig.yaml` | L40S 和 GB200 NVL 两套队列。user1 的预留队列使用 `Never`，user2 的预留队列使用 `Any`。 |
| `config/*values.yaml`、`config/postrender-*.py` | 渲染模拟器和插件，将节点、资源和服务账号权限限定在实验范围内。 |
| `config/examples/` | 可由两个实验账号在控制台导入的 YAML。 |
| `config/*.patch`、`config/*.Containerfile` | 两个插件的后端补丁和重建入口。 |

## 操作与验收

按中文手册用两个独立会话登录 **user1** 和 **user2**。Module 3 的 Workbench 选择 **Jupyter | PyTorch | CUDA | Python 3.12** 和项目级 **Reserved GPU**。Fake GPU 可验证队列、配额、抢占和模拟 `nvidia-smi`，真实 CUDA 计算需要物理 GPU。 [五模块中文 UI 手册](config/部署与验证.md#中文-ui-操作手册) · [验收记录](config/验收记录.md)

## 接入 Argo CD

用固定提交的 Chart、目标环境参数和后处理脚本生成清单，再把渲染结果放到 Argo CD 的应用路径。按命名空间和基础资源、Fake GPU、队列、两个 Console 插件的顺序同步。Booking 会更新 `showroom-gpu` Cohort 和两条预留 ClusterQueue 的标称配额。配置差异忽略时只针对这三个资源中的 `nominalQuota`，并启用 `RespectIgnoreDifferences=true`，以保留预约生效后的额度。共享 Console 的插件列表应由集群既有的配置流程管理。
