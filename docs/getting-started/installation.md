# Installation Guide

Warehouse Together supports production deployment with Docker Compose on a
single Linux server.

```bash
git clone https://github.com/WarehouseTogether/warehouse-together.git
cd warehouse-together
./warehouse-together install --generate-secrets
```

Before exposing the service, configure the public URL, handset origins, and
initial administrator settings in `.env`. See
[Deployment and configuration](../operations/deployment.md) for the supported
environment options and production checklist.

For component-specific installation, such as a Print Worker running near
physical printers, see the relevant [component documentation](../README.md#components-and-features).

After installation, follow [warehouse setup](../user-guide/warehouse-setup.md) to configure master data, processes, opening stock, and operational acceptance.
