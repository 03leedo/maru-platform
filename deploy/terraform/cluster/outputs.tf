output "private_ip" {
  value = openstack_compute_instance_v2.node.access_ip_v4
}

output "public_ip" {
  value = var.floating_ip_pool == "" ? null : openstack_networking_floatingip_v2.public[0].address
}

output "next" {
  description = "다음 할 일"
  value       = "ssh ubuntu@<IP> 'sudo cat /etc/rancher/k3s/k3s.yaml' > kubeconfig (server 주소를 IP로 바꾼다) → deploy/terraform/platform"
}
