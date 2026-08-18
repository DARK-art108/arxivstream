# Production deployment

Replace all `ACCOUNT_ID`, `REGION`, `IMAGE_TAG`, role ARN, secret, DNS, and
database placeholders before applying. Production databases and Redis should
use managed services; the Compose credentials are local-only.

1. Create the EKS cluster with `eksctl create cluster -f deployment/eks/cluster.yaml`.
2. Confirm the EBS CSI add-on and `gp3` StorageClass are healthy.
3. Create the Pod Identity association declared in the eksctl config. For IRSA,
   annotate the ServiceAccount with the role ARN and configure its OIDC trust.
4. Install External Secrets Operator and replace the region, secret key, DNS,
   and TLS issuer placeholders in `network-cache-monitoring.yaml`.
5. Apply storage, platform, Prefect, then network/cache/monitoring manifests.
   OpenSearch security is deliberately
   disabled in these internal-only manifests; enable TLS/security before any
   public exposure.
6. Install kube-prometheus-stack (including kube-state-metrics/node-exporter),
   Alloy, Grafana, OpenCost, and Kepler with values under `deployment/helm/`.
   Pin chart versions in the release pipeline.

GitHub deployment uses OIDC only. The AWS role trust policy should restrict
`token.actions.githubusercontent.com:sub` to this repository, `main`, and the
production environment. Grant only ECR push, EKS describe, and narrowly scoped
Kubernetes deployment permissions.
