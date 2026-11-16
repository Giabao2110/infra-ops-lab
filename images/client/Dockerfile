# "Outside" client on the edge network (10.88.1.0/24): a partner or an Internet user.
# It can only reach what the router publishes with DNAT.
FROM alpine:3.20

RUN apk add --no-cache python3 curl openssh-client bind-tools iproute2 iputils tini

ENTRYPOINT ["/sbin/tini", "--"]
CMD ["sleep", "infinity"]
