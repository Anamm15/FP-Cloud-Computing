preparation
- cd bin
- sh download.sh to download all the tools you need
- source set.sh to set PATH, so that the files in this directory can be called without the directory prefix


installing a kind cluster
- cd setup-cluster/kind
- edit cluster-config.yaml
- run the script 1-create-cluster.sh to create the cluster
- run the script 2-set-config.sh to get the kubeconfig
- for the kubernetes dashboard, see the visualizer folder

installing a k3s cluster
#make sure bash and tmux
- cd setup-cluster/k3s-cluster
- ./01-setup.sh
- cd _k3s
- source /start.sh to start
- ./stop.sh to stop
- wait until control plane showed
- to show the status, attach to console using tmux -S ./tmux-server at -t0
- this also include the octant (kubernetes dashboard, no need to run the visualizer), attach to console using tmux -S ./tmux-octant at -t0


running the visualizer
- cd setup-cluster/visualizer
- make sure you have set KUBECONFIG (check with echo $KUBECONFIG)
- ./start.sh
- check the console with sudo tmux -S tmux-octant at -t0
- check with a browser on port <ip>:22222
