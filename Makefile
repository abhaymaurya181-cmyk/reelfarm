.PHONY: up down status render-one deploy submit-job watch chaos grafana dashboard cost ui api-types

up:      ## Create the kind cluster, storage, NATS, Postgres and KEDA
	./scripts/cluster-up.sh

down:    ## Delete the kind cluster
	./scripts/cluster-down.sh

status:  ## Show nodes (with pool labels) and pods
	kubectl get nodes -L reelfarm.io/pool,node.kubernetes.io/instance-type
	kubectl -n reelfarm get pods -o wide

render-one:  ## Phase 1 demo: build worker, make a scene, render one frame on a spot node
	./scripts/render-one.sh

deploy:      ## Build + deploy the API and workers
	./scripts/deploy.sh

submit-job:  ## Phase 2 demo: submit a 20-frame job and watch it finish
	./scripts/submit-job.sh 20

watch:       ## Phase 3 demo: queue length and worker count every 2 s (Ctrl-C to stop)
	./scripts/watch.sh

chaos:       ## Phase 4 demo: break pods, nodes and the API mid-job; every frame must still be right
	./scripts/chaos.sh

grafana:     ## Phase 5: open Grafana on http://localhost:3000 (password in .env)
	@grep '^GRAFANA_ADMIN_PASSWORD' .env | sed 's/GRAFANA_ADMIN_PASSWORD=/user admin, password /'
	kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80

dashboard:   ## Regenerate the Grafana dashboard ConfigMap from gen_dashboard.py and apply it
	python3 infra/k8s/monitoring/gen_dashboard.py
	kubectl apply -f infra/k8s/monitoring/dashboard-reelfarm.yaml

cost:        ## Phase 6: cost, spot savings and CO2 for a job (JOB=<id>, default newest)
	./scripts/cost.sh $(JOB)

ui:          ## Phase 7: open the web UI on http://localhost:3001
	@echo "ReelFarm UI on http://localhost:3001 (Ctrl-C to stop)"
	kubectl -n reelfarm port-forward svc/ui 3001:3001

api-types:   ## Regenerate ui/openapi.json and the UI's TypeScript types from the API code
	./scripts/gen-api-types.sh
