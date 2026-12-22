# Cloud Computing Final Project

This repository contains a campus cloud built from several laptops: IaaS, a container service, provider operations, a PaaS, and the VDC Notes SaaS application. To install and test it from scratch, follow the [phase-by-phase guide](GUIDE.md).

## What each folder contains

| Folder | Contents | Start here |
| --- | --- | --- |
| [`cloud2023/`](cloud2023) | The cluster kit and lab material, laid out like [rm77/cloud2023](https://github.com/rm77/cloud2023) with this project's changes | [Table below](#cloud2023) |
| [`provider/`](provider) | Service provider operations: cluster configuration, catalog, metering, scale-down, scheduler, recovery, and runbooks | [`provider/README.md`](provider/README.md), [`provider/runbook.md`](provider/runbook.md) |
| [`paas/`](paas) | The application platform: the `paas` API and CLI, controller, router, autoscaler, PostgreSQL storage, manifests, and a sample customer pipeline | [`paas/README.md`](paas/README.md) |
| [`saas/`](saas) | The VDC Notes application (Next.js), copied from [Anamm15/vdc-notes](https://github.com/Anamm15/vdc-notes) | [`saas/README.md`](saas/README.md), [`saas/deploy/README.md`](saas/deploy/README.md) |
| [`evidence/`](evidence) | Test evidence (screenshots and a PDF), one folder per phase (`Fase 1` to `Fase 8`). `Fase 5` and `Fase 8` are still empty. | |
| [`.github/workflows/`](.github/workflows) | The PaaS infrastructure pipeline. GitHub only reads workflows from this location. | [`paas-infra.yml`](.github/workflows/paas-infra.yml) |

### cloud2023

| Folder | Contents |
| --- | --- |
| [`vdc-cluster/`](cloud2023/vdc-cluster/README.md) | The hub, spokes, tenant networks, `cluster.sh`, and the [Cloud API](cloud2023/vdc-cluster/cloud/README.md) |
| [`vdc-containers/`](cloud2023/vdc-containers/README.md) | Container as a Service on tenant VMs, including the automatic scale-down worker |
| [`vdc-k8s/`](cloud2023/vdc-k8s/README.md) | The Kubernetes (k3s) service for tenants |
| [`vdc-portal/`](cloud2023/vdc-portal/README.md) | The web console for consumers, providers, and auditors |
| [`iac-lab/`](cloud2023/iac-lab/README.md) | Infrastructure as Code: `vdc.py`, the API client, and the Ansible and CI/CD exercises |
| [`vm01/`](cloud2023/vm01/README.md) | The basic QEMU/KVM VM lab |
| [`containers/`](cloud2023/containers) | runc, Docker, and Compose lab material |
| [`kubernetes/`](cloud2023/kubernetes) | Kubernetes lab material and research experiments |

Compared with the original repository, `vdc-cluster/scheduler` moved to `provider/scheduler` and `vdc-cluster/cluster.conf` to `provider/cluster.conf`, while `vdc_meter.py`, `metrics.json`, and the sample metrics in `vdc-portal` moved to `provider/meter`.

### provider

| Folder / file | Contents |
| --- | --- |
| [`cluster.conf`](provider/cluster.conf) | The cluster configuration in use, read by `cluster.sh` and the image build |
| [`catalog/`](provider/catalog/README.md) | Flavors, images, quotas, container host configuration, and the registration scripts |
| [`meter/`](provider/meter/README.md) | The add-on meter, rates, and the billing guide |
| [`scale-down/`](provider/scale-down/README.md) | The scale-down mechanism and its manual script |
| [`scheduler/`](provider/scheduler/README.md) | Guest placement policies and the tools to test them |
| [`recovery/`](provider/recovery/README.md) | Automatic recovery when a laptop is lost |
| [`runbooks/`](provider/runbooks) | [Add a laptop](provider/runbooks/add-laptop.md) · [Remove a laptop](provider/runbooks/remove-laptop.md) · [Recover a laptop](provider/runbooks/recover-laptop.md) · [Onboard a tenant](provider/runbooks/onboard-tenant.md) · [Metering and billing](provider/runbooks/metering-billing.md) |

### paas

| Folder | Contents |
| --- | --- |
| [`api/`](paas/api) | The PaaS API and the playbook for customer requests |
| [`controller/`](paas/controller) | Application deployment and scaling, the Nginx router, and PostgreSQL storage |
| [`autoscaler/`](paas/autoscaler) | The RPS-based autoscaler, its worker, and its policy |
| [`client/`](paas/client) | The `paas` CLI for customers |
| [`deploy/`](paas/deploy) | The tenant manifest, the application manifest, and the playbook |
| [`customer/`](paas/customer) | A sample customer application repository |
| [`tests/`](paas/tests) | Automated tests |

## How the parts relate

```text
saas/ ──deploy──▶ paas/ ──▶ cloud2023/vdc-containers ──▶ cloud2023/vdc-cluster (Cloud API, hub, spokes)
                                                              ▲
provider/ (catalog, meter, scale-down, scheduler, recovery) ──┘        cloud2023/vdc-portal: the users' entry point
```

These folders refer to each other through relative paths, so keep them together in one checkout. For example, `cluster.sh` reads `provider/cluster.conf`, the portal reads `provider/catalog` and `provider/meter`, the PaaS and recovery use `cloud2023/iac-lab/vdc_api.py`, and the Cloud API reads the worker key in `paas/`.

## Updating the saas/ copy

`saas/` was copied from `Anamm15/vdc-notes` at commit `7127e1f` without its Git history, so that its contents are stored in this repository. The only difference is that `saas/README.md` and `saas/deploy/README.md` are translated into English here. Application and CI/CD pipeline changes are still made in that repository, and the workflow in `saas/.github/` does not run from here. After a change there, replace the contents of `saas/` with the new version, keep or redo the English READMEs, and update the commit above.

## Moving a running deployment

Runtime files are not in Git. To move a deployment from the old layout to this one, stop the services and the cluster first, then move these files.

| Old location | New location |
| --- | --- |
| `vdc-cluster/{state,images,logs,host.conf}` | `cloud2023/vdc-cluster/` |
| `vdc-cluster/cluster.conf` | `provider/cluster.conf` |
| `vdc-containers/state/` | `cloud2023/vdc-containers/state/` |
| `vdc-portal/state/` | `provider/meter/state/` |
| `iac-lab/paas/.autoscale-*` | `paas/` |
| `iac-lab/recovery/{recovery.yaml,state}` | `provider/recovery/`, then change `hubctl:` to `./cloud2023/vdc-cluster/cluster.sh hubctl` |

Some files store absolute paths, so moving them is not enough: VM disks with `CLONE=linked` (they refer to `images/*.qcow2`), Python virtual environments, and the systemd units from `cluster.sh autostart on` or `cloud enable`. This procedure has not been tested on a running cluster, so back up `state/` first.
