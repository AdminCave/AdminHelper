Name:           adminhelper-agent
Version:        __VERSION__
Release:        1%{?dist}
Summary:        AdminHelper Agent — FRPC Sync + Monitoring
License:        GPL-3.0-or-later AND Apache-2.0
URL:            https://admincave.com
Vendor:         Admin Cave <packages@admincave.com>
Packager:       Admin Cave <packages@admincave.com>

Source0:        %{name}-%{version}.tar.gz

# Payload is a prebuilt, stripped Go binary — no debuginfo to extract.
# Without this, rpm >= 4.14 runs find-debuginfo and aborts with an empty
# debugfiles.list, producing no RPM at all.
%global debug_package %{nil}

Requires:       systemd
Suggests:       smartmontools
Obsoletes:      srm-frpc-client < %{version}
Obsoletes:      srm-monitor-agent < %{version}
Obsoletes:      srm-agent < %{version}
Conflicts:      srm-frpc-client
Conflicts:      srm-monitor-agent
Conflicts:      srm-agent

%description
Unified agent for AdminHelper. Combines FRP Client
(frpc) with automatic config sync and system monitoring in a single
Go binary. Replaces srm-frpc-client, srm-monitor-agent, and srm-agent packages.

%prep
%setup -q

%install
mkdir -p %{buildroot}/usr/bin
mkdir -p %{buildroot}/usr/lib/systemd/system
mkdir -p %{buildroot}/etc/frp/pki
mkdir -p %{buildroot}/etc/adminhelper

cp usr/bin/adminhelper-agent %{buildroot}/usr/bin/adminhelper-agent
cp usr/bin/frpc %{buildroot}/usr/bin/frpc

cp usr/lib/systemd/system/frpc.service %{buildroot}/usr/lib/systemd/system/
cp usr/lib/systemd/system/adminhelper-agent.service %{buildroot}/usr/lib/systemd/system/
cp usr/lib/systemd/system/adminhelper-agent.timer %{buildroot}/usr/lib/systemd/system/

%files
%license frpc-LICENSE
%attr(755,root,root) /usr/bin/adminhelper-agent
%attr(755,root,root) /usr/bin/frpc
/usr/lib/systemd/system/frpc.service
/usr/lib/systemd/system/adminhelper-agent.service
/usr/lib/systemd/system/adminhelper-agent.timer
%dir %attr(700,root,root) /etc/frp
%dir %attr(700,root,root) /etc/frp/pki
%dir %attr(700,root,root) /etc/adminhelper

%post
systemctl daemon-reload >/dev/null 2>&1 || true
# Alte Units aufraeumen
for unit in srm-frpc-sync.timer srm-frpc-sync.service srm-monitor-agent.timer srm-monitor-agent.service srm-agent.timer srm-agent.service; do
    if [ -f "/etc/systemd/system/${unit}" ]; then
        systemctl stop "${unit}" 2>/dev/null || true
        systemctl disable "${unit}" 2>/dev/null || true
        rm -f "/etc/systemd/system/${unit}"
    fi
done
systemctl daemon-reload >/dev/null 2>&1 || true
# $1 == 1: Erstinstallation; posttrans kennt keinen Zaehler, der Marker sagt ihm,
# dass es Timer und frpc einschalten soll.
if [ "$1" -eq 1 ]; then
    mkdir -p /etc/adminhelper
    : > /etc/adminhelper/.fresh-install
else
    # Der Marker einer abgebrochenen Installation machte aus dem Upgrade eine Installation.
    rm -f /etc/adminhelper/.fresh-install
fi

%preun
# $1 == 0: Uninstall (stop + disable). $1 == 1: Upgrade, nichts tun: dieses Skript
# laeuft dann nach dem post des neuen Pakets, dessen posttrans neu startet.
if [ "$1" -eq 0 ]; then
    systemctl stop adminhelper-agent.timer 2>/dev/null || true
    systemctl stop frpc.service 2>/dev/null || true
    systemctl disable adminhelper-agent.timer 2>/dev/null || true
    systemctl disable frpc.service 2>/dev/null || true
fi

%postun
systemctl daemon-reload >/dev/null 2>&1 || true

%posttrans
# Laeuft bei Installation und Upgrade zuletzt, beim Upgrade nach preun und postun
# des alten Pakets; aeltere Pakete stoppen dort Timer und frpc auch beim Upgrade.
# Installation (Marker aus post): Timer aktivieren, laeuft ohne Config harmlos
# (Sync/Push skippen still); frpc.service nur, wenn bereits provisioniert.
# Upgrade: neu starten, was eingeschaltet ist oder laeuft (frpc dann auf dem neuen Binary);
# eine abgeschaltete Unit bleibt abgeschaltet (R-2468, R-2551). Der .wants-Link zaehlt mit: Pakete bis 0.48 legten
# die Units unter /etc/systemd/system ab, ihr Link zeigt danach ins Leere.
# reenable statt enable setzt einen solchen Link neu (R-2152).
if [ -f /etc/adminhelper/.fresh-install ]; then
    systemctl reenable adminhelper-agent.timer >/dev/null 2>&1 || true
    systemctl start adminhelper-agent.timer >/dev/null 2>&1 || true
    if [ -f /etc/frp/frpc.toml ]; then
        systemctl reenable frpc.service >/dev/null 2>&1 || true
        systemctl restart frpc.service >/dev/null 2>&1 || true
    fi
else
    for unit in adminhelper-agent.timer frpc.service; do
        case "$unit" in *.timer) target=timers.target ;; *) target=multi-user.target ;; esac
        if systemctl is-enabled --quiet "$unit" 2>/dev/null || [ -L "/etc/systemd/system/$target.wants/$unit" ]; then
            systemctl reenable "$unit" >/dev/null 2>&1 || true
            systemctl restart "$unit" >/dev/null 2>&1 || true
        else
            systemctl try-restart "$unit" >/dev/null 2>&1 || true
        fi
    done
fi
rm -f /etc/adminhelper/.fresh-install
if systemctl is-active --quiet adminhelper-agent.timer 2>/dev/null; then
    echo "adminhelper-agent installiert. Timer ist aktiv (laeuft alle 5 Minuten)."
else
    echo "adminhelper-agent installiert. Der Timer laeuft nicht; einschalten: sudo systemctl enable --now adminhelper-agent.timer"
fi
echo "Einrichtung (Server + Monitor + FRP): sudo adminhelper-agent provision --url <ADMINHELPER_URL> --token-stdin --server-id <ID>  (Token danach einfuegen, Enter)"
echo "Nur Monitoring (alternativ):          sudo adminhelper-agent monitor init --url <MONITOR_URL> --api-key-stdin --server-id <ID>  (Key danach einfuegen, Enter)"
