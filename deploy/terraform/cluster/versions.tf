terraform {
  required_version = ">= 1.6"
  required_providers {
    openstack = {
      source  = "terraform-provider-openstack/openstack"
      version = "~> 3.0"
    }
  }
}

# 인증은 OpenStack이 주는 clouds.yaml 또는 OS_* 환경 변수(openrc)로 한다. 이 폴더에 비밀값을 두지 않는다.
provider "openstack" {
  cloud = var.cloud
}
