# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

# The tools the release signs with: minisign for the Windows update set and SHA256SUMS, dpkg,
# apt-utils, createrepo_c, rpm and gpg for the agent repo. The job signing-tools builds this image
# without any secret; the release job loads it and signs inside it without network, so nothing is
# installed in the job that holds the signing keys (R-1836). ci.yml builds it on every PR and runs
# repo_build_test.sh and windows_update_set_test.sh in it.
FROM ubuntu:26.04@sha256:d66b366dac61b575bee2aef07e9c26e8070096fbe84a3d4d3eb0da069b5d76db
# update leaves an unreachable archive at a warning and exit 0, and install then finds no package
# (R-1891): --error-on=any fails it, and the loop runs update and install again after a pause.
RUN for attempt in 1 2 3 4; do \
        if apt-get -o Acquire::Retries=5 update -qq --error-on=any \
            && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=5 install -y -qq --no-install-recommends \
                minisign dpkg-dev apt-utils createrepo-c rpm gnupg gpg-agent gzip; then \
            break; \
        fi; \
        [ "$attempt" -lt 4 ] || exit 1; \
        sleep $((attempt * 30)); \
    done \
    && rm -rf /var/lib/apt/lists/*
