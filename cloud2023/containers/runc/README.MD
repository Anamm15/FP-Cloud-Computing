runc is a low level container runtime

spec: to create the spec in config.json, runc spec

edit config.json:

process sh, -c, while true;do sleep 1000;done

userid --> 0 is root

groupid

terminal --> false, so that the container can be detached

rootfs : readonly --> false so that it is writable

by default the rootfs directory has to be prepared

to prepare the rootfs you can extract it from a container on docker hub

#mkdir -p rootfs #docker export $(docker run -d alpine:3.18) | tar -C rootfs -xv

run container

runc run -d
show container list

runc list
exec as a specific user

runc exec -t --user 1000:1000 /bin/sh without --user it uses the default in config.json
kill a process

runc kill KILL
delete a container

runc delete
