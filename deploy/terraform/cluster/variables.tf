variable "cloud" {
  description = "clouds.yaml의 클라우드 이름(비우면 OS_* 환경 변수)"
  type        = string
  default     = null
}

variable "name" {
  description = "VM과 보안 그룹 이름"
  type        = string
  default     = "noticedelta-k3s"
}

variable "image_name" {
  description = "Ubuntu 이미지 이름(22.04 또는 24.04)"
  type        = string
}

variable "flavor_name" {
  description = "VM 크기. k3s 구성은 2 vCPU / 4GB 이상(docs/deploy-k3s.md). VM 한 대 구성(docs/deploy.md)은 2GB로도 돈다"
  type        = string
}

variable "network_name" {
  description = "VM을 붙일 네트워크"
  type        = string
}

variable "key_pair" {
  description = "SSH 키 쌍 이름(OpenStack에 미리 올린 공개 키)"
  type        = string
}

variable "disk_gb" {
  description = "부팅 볼륨 크기. 원문·DB·이미지·백업을 담는다"
  type        = number
  default     = 60
}

variable "admin_cidr" {
  description = "SSH(22)와 쿠버네티스 API(6443)를 열어 줄 관리자 주소 대역. 0.0.0.0/0으로 두지 않는다"
  type        = string
}

variable "floating_ip_pool" {
  description = "공인 IP 풀 이름. 비우면 공인 IP를 붙이지 않는다(학내망 전용)"
  type        = string
  default     = ""
}

variable "k3s_version" {
  description = "설치할 k3s 판(고정한다)"
  type        = string
  default     = "v1.31.4+k3s1"
}
