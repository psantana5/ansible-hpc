# Rocky Linux 9 with systemd as PID 1, so that the roles can start services.
FROM docker.io/rockylinux/rockylinux:9
RUN dnf -y install systemd python3 sudo procps-ng iproute && dnf clean all \
 && (cd /lib/systemd/system/sysinit.target.wants/ && for i in *; do [ "$i" = systemd-tmpfiles-setup.service ] || rm -f "$i"; done) \
 && rm -f /lib/systemd/system/multi-user.target.wants/* /etc/systemd/system/*.wants/* \
          /lib/systemd/system/local-fs.target.wants/* /lib/systemd/system/sockets.target.wants/*udev* \
          /lib/systemd/system/sockets.target.wants/*initctl*
CMD ["/usr/sbin/init"]
