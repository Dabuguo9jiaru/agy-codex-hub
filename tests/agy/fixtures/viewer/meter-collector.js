'use strict';

exports.getPluginSettings = () => ({ directBackupAccountQuotaQueryEnabled: false });
exports.fetchQuotaSnapshotFromHost = async () => ({ ok: true, snapshot: { pools: [] } });
