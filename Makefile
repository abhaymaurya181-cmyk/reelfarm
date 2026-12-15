.PHONY: up down status render-one deploy submit-job watch chaos demo record-demo e2e sweep dataset grafana dashboard cost ui api-types gke-bootstrap gke-up gke-down gke-delete gke-submit gke-ui gke-grafana gke-status train mlflow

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

demo:        ## Phase 9: the whole story: 100 frames, 0 -> N workers, a spot node killed, back to 0, cost
	./scripts/demo.sh

record-demo: ## Phase 9: record the demo (Playwright + demo.sh) into docs/demo/ (mp4, gif)
	./scripts/record-demo.sh

e2e:         ## Phase 9: browser smoke test against make ui (submit a job, see it finish)
	cd ui && pnpm exec playwright test e2e/smoke.spec.ts

sweep:       ## ML-1: render varied scenes/samples/load through the farm (training data, ~30 min)
	python3 scripts/sweep.py

train: ## ML-2: train the render-time model in the cluster (MLflow, gate, @champion)
	./scripts/train.sh

mlflow: ## ML-2: open MLflow on http://localhost:5000 (port-forward)
	kubectl -n reelfarm port-forward svc/mlflow 5000:5000

dataset:     ## ML-1: export the training table to ml/data/renders.csv and summarise it
	python3 scripts/dataset.py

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

# ---- Phase 8: GKE (settings in .env; see docs/decisions/0010-gke.md) ----
GKE_KUBECONFIG := $(HOME)/.kube/reelfarm-gke

gke-bootstrap: ## Once: new GCP project + billing link + Terraform state bucket
	./scripts/gcp-bootstrap.sh

gke-up:      ## Terraform the cluster, install the platform, deploy CI-built images
	./scripts/gke-up.sh

gke-status:  ## Nodes (pools) and pods on GKE
	KUBECONFIG=$(GKE_KUBECONFIG) kubectl get nodes -L reelfarm.io/pool,cloud.google.com/gke-spot
	KUBECONFIG=$(GKE_KUBECONFIG) kubectl -n reelfarm get pods -o wide

gke-submit:  ## A 12-frame job on GKE; spot nodes scale 0 -> N -> 0
	KUBECONFIG=$(GKE_KUBECONFIG) ./scripts/submit-job.sh 12

gke-ui:      ## Web UI from GKE on http://localhost:3001
	KUBECONFIG=$(GKE_KUBECONFIG) kubectl -n reelfarm port-forward svc/ui 3001:3001

gke-grafana: ## Grafana from GKE on http://localhost:3000
	KUBECONFIG=$(GKE_KUBECONFIG) kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80

gke-down:    ## terraform destroy (cluster, registry, buckets, identities, budget)
	./scripts/gke-down.sh

gke-delete:  ## After gke-down: delete the whole GCP project (restorable for 30 days)
	./scripts/gcp-delete-project.sh
