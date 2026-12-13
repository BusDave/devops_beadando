# The local Kubernetes cluster, declaratively (course tools: OpenTofu + kind).
#   tofu -chdir=infra init && tofu -chdir=infra apply      (or: make cluster-up)
# A second apply reports "No changes"; changing the node image or the node
# layout makes OpenTofu replace the cluster. Everything inside the cluster is
# configured by scripts/bootstrap.sh and then by Argo CD from Git.

variable "node_image" {
  description = "kind node image, pinned by digest (Kubernetes 1.34)"
  type        = string
  default     = "kindest/node:v1.34.11@sha256:44e222ee2132dab25ff87301682f89eb82c7880ea3a1bf543bfe9708fd08d67d"
}

resource "kind_cluster" "sensorhub" {
  name           = "sensorhub"
  node_image     = var.node_image
  wait_for_ready = true

  kind_config {
    kind        = "Cluster"
    api_version = "kind.x-k8s.io/v1alpha4"
    networking {
      api_server_address = "127.0.0.1"
    }
    node {
      role = "control-plane" # single node, sized for an 8 GB laptop
    }
  }
}

output "kubectl_context" {
  value = "kind-${kind_cluster.sensorhub.name}"
}
