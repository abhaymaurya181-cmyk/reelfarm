.PHONY: up down status render-one

up:      ## Create the kind cluster and storage
	./scripts/cluster-up.sh

down:    ## Delete the kind cluster
	./scripts/cluster-down.sh

status:  ## Show nodes (with pool labels) and pods
	kubectl get nodes -L reelfarm.io/pool,node.kubernetes.io/instance-type
	kubectl -n reelfarm get pods -o wide

render-one:  ## Phase 1 demo: build worker, make a scene, render one frame on a spot node
	./scripts/render-one.sh
