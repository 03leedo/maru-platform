variable "kubeconfig" {
  description = "k3s에서 받은 kubeconfig 경로(저장소 밖에 둔다)"
  type        = string
  default     = "~/.kube/noticedelta.yaml"
}

variable "keda_version" {
  description = "KEDA 차트 판(고정한다)"
  type        = string
  default     = "2.16.1"
}
