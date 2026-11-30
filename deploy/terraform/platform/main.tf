# 클러스터 위의 공통 부품: 앱 네임스페이스와 KEDA. 앱 자체는 kustomize(deploy/k3s)로 올린다.
# 비밀값(API 키, DB 비밀번호, 금고 키)은 Terraform 상태 파일에 평문으로 남으므로 여기서 다루지 않는다.
# kubectl로 따로 만든다(docs/deploy-k3s.md "비밀값").

resource "kubernetes_namespace" "app" {
  metadata {
    name = "noticedelta"
    labels = {
      "pod-security.kubernetes.io/enforce" = "baseline"
      "pod-security.kubernetes.io/warn"    = "restricted"
    }
  }
  lifecycle {
    ignore_changes = [metadata[0].annotations] # kubectl apply -k가 남기는 주석
  }
}

resource "helm_release" "keda" {
  name             = "keda"
  repository       = "https://kedacore.github.io/charts"
  chart            = "keda"
  version          = var.keda_version
  namespace        = "keda"
  create_namespace = true
}
