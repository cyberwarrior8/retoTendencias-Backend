#!/bin/sh
set -eu
mc alias set local http://127.0.0.1:9000 pacc-local "$S3_PASSWORD" >/dev/null
mc mb --ignore-existing local/pacc-expedientes
mc anonymous set none local/pacc-expedientes
mc version enable local/pacc-expedientes
provisionar() {
  tenant="$1"
  usuario="pacc-servicio-$tenant"
  cat > /tmp/policy.json <<EOF
{
  "Version":"2012-10-17",
  "Statement":[{
    "Effect":"Allow",
    "Action":["s3:GetObject","s3:GetObjectVersion","s3:PutObject"],
    "Resource":["arn:aws:s3:::pacc-expedientes/$tenant/*"]
  },{
    "Effect":"Allow",
    "Action":["s3:ListBucket"],
    "Resource":["arn:aws:s3:::pacc-expedientes"],
    "Condition":{"StringLike":{"s3:prefix":["$tenant/*"]}}
  }]
}
EOF
  mc admin policy create local "$usuario" /tmp/policy.json >/dev/null
  mc admin user add local "$usuario" "$2" >/dev/null
  mc admin policy attach local "$usuario" --user "$usuario" >/dev/null
}
provisionar 101 "$S3_A"
provisionar 202 "$S3_B"
