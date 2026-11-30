# VM 한 대에 k3s(서버 겸 에이전트)를 올린다. 노드를 늘릴 때는 에이전트 VM을 같은 방식으로 더하고
# 원문 저장소를 S3로 옮긴다(docs/deploy-k3s.md "노드를 늘릴 때").

data "openstack_images_image_v2" "ubuntu" {
  name        = var.image_name
  most_recent = true
}

resource "openstack_networking_secgroup_v2" "node" {
  name        = var.name
  description = "NoticeDelta k3s: 웹(80/443)은 모두, SSH·API는 관리자만"
}

resource "openstack_networking_secgroup_rule_v2" "web" {
  for_each          = toset(["80", "443"])
  security_group_id = openstack_networking_secgroup_v2.node.id
  direction         = "ingress"
  ethertype         = "IPv4"
  protocol          = "tcp"
  port_range_min    = tonumber(each.key)
  port_range_max    = tonumber(each.key)
  remote_ip_prefix  = "0.0.0.0/0"
}

resource "openstack_networking_secgroup_rule_v2" "admin" {
  for_each          = toset(["22", "6443"])
  security_group_id = openstack_networking_secgroup_v2.node.id
  direction         = "ingress"
  ethertype         = "IPv4"
  protocol          = "tcp"
  port_range_min    = tonumber(each.key)
  port_range_max    = tonumber(each.key)
  remote_ip_prefix  = var.admin_cidr
}

resource "openstack_compute_instance_v2" "node" {
  name            = var.name
  flavor_name     = var.flavor_name
  key_pair        = var.key_pair
  security_groups = [openstack_networking_secgroup_v2.node.name]
  user_data       = templatefile("${path.module}/cloud-init.yaml.tftpl", { k3s_version = var.k3s_version })

  block_device {
    uuid                  = data.openstack_images_image_v2.ubuntu.id
    source_type           = "image"
    destination_type      = "volume"
    volume_size           = var.disk_gb
    boot_index            = 0
    delete_on_termination = false # VM을 지워도 원문·DB가 든 디스크는 남긴다
  }

  network {
    name = var.network_name
  }
}

data "openstack_networking_port_v2" "node" {
  device_id  = openstack_compute_instance_v2.node.id
  network_id = openstack_compute_instance_v2.node.network[0].uuid
}

resource "openstack_networking_floatingip_v2" "public" {
  count = var.floating_ip_pool == "" ? 0 : 1
  pool  = var.floating_ip_pool
}

resource "openstack_networking_floatingip_associate_v2" "public" {
  count       = var.floating_ip_pool == "" ? 0 : 1
  floating_ip = openstack_networking_floatingip_v2.public[0].address
  port_id     = data.openstack_networking_port_v2.node.id
}
