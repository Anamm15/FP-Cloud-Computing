# A container host image: an Alpine cloud image with Docker, Docker Compose and vdc-host
# already in it, and optionally some container images pulled. Hosts made from it start
# without installing anything, so tenants need no internet for that. Run through build.sh.
packer {
  required_plugins {
    qemu = {
      source  = "github.com/hashicorp/qemu"
      version = ">= 1.1.0"
    }
  }
}

variable "base" {
  type        = string
  description = "the Alpine cloud image (qcow2) to start from, e.g. the file given to cluster.sh image add alpine"
}
variable "ssh_key" {
  type        = string
  description = "private key for this build only (build.sh makes it)"
}
variable "out_dir" {
  type    = string
  default = "../state/image"
}
variable "accel" {
  type    = string
  default = "kvm"
}
variable "preload" {
  type        = string
  default     = ""
  description = "container images to pull into the image, space-separated (e.g. 'nginx:alpine alpine:3.20')"
}

variable "seed_dir" {
  type        = string
  description = "private working directory containing the build's cloud-init seed"
}

source "qemu" "docker" {
  iso_url          = var.base
  iso_checksum     = "none"
  disk_image       = true
  use_backing_file = false
  disk_size        = "8G"
  disk_compression = true
  format           = "qcow2"
  accelerator      = var.accel
  memory           = 1024
  cpus             = 2
  headless         = true
  net_device       = "virtio-net"
  disk_interface   = "virtio"
  cd_files         = ["${var.seed_dir}/meta-data", "${var.seed_dir}/user-data"]
  cd_label         = "cidata"
  communicator     = "ssh"
  ssh_username     = "alpine"
  ssh_private_key_file = var.ssh_key
  ssh_timeout      = "3m"
  shutdown_command = "doas -n sh -ec 'rm -f /etc/ssh/ssh_host_* /root/.ssh/authorized_keys /home/alpine/.ssh/authorized_keys; sync; poweroff'"
  output_directory = "${var.out_dir}/build"
  vm_name          = "docker-alpine.qcow2"
}

build {
  sources = ["source.qemu.docker"]

  provisioner "file" {
    source      = "${path.root}/../host/vdc-host"
    destination = "/tmp/vdc-host"
  }
  provisioner "shell" {
    inline = ["cloud-init status --wait", "doas -n install -m 755 /tmp/vdc-host /usr/local/bin/vdc-host", "rm /tmp/vdc-host"]
    timeout = "3m"
  }
  provisioner "shell" {
    script = "${path.root}/../host/host-setup.sh"
    execute_command = "doas -n /bin/sh '{{ .Path }}'"
    timeout = "7m"
  }
  provisioner "shell" {
    environment_vars = ["VDC_PRELOAD_IMAGES=${var.preload}"]
    inline = ["for image in $VDC_PRELOAD_IMAGES; do echo \"Preloading $image\"; doas -n timeout -k 10 180 docker pull -q \"$image\" || exit 1; done"]
    timeout = "25m"
  }
  # the guest made from the image runs cloud-init again and gets its own keys and identity
  provisioner "shell" {
    inline = [
      "doas -n rc-service docker stop",
      "doas -n cloud-init clean --logs --seed",
      "doas -n sh -c ': > /etc/machine-id'",
    ]
  }
}
