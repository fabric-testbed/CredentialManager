import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

// Shown in place of the Storage pages on a deployment with no Ceph Manager.
export default function StorageDisabled() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Storage is not enabled in this environment</CardTitle>
      </CardHeader>
      <CardContent>
        <p className="m-0 text-sm text-fabric-ink-body">
          This deployment is not connected to a FABRIC Ceph Manager, so storage
          volumes and buckets are not available here.
        </p>
      </CardContent>
    </Card>
  );
}
