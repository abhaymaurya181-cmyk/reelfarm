.PHONY: up down status

up:      ## Create the kind cluster and storage
	./scripts/cluster-up.sh

down:    ## Delete the kind cluster
	./scripts/cluster-down.sh

status:  ## Show nodes (with pool labels) and pods
	kubectl get nodes -L reelfarm.io/pool,node.kubernetes.io/instance-type
	kubectl -n reelfarm get pods -o wide
