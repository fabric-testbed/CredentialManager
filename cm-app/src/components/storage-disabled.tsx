import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

// Shown in place of the Storage pages when Storage is off here, or when we
// could not find out whether it is.
export default function StorageDisabled({
  unavailable = false,
}: {
  unavailable?: boolean;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          {unavailable
            ? "Storage status could not be determined"
            : "Storage is not enabled in this environment"}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <p className="m-0 text-sm text-fabric-ink-body">
          {unavailable
            ? "Reload the page to try again."
            : "This deployment is not connected to a FABRIC Ceph Manager, so storage volumes and buckets are not available here."}
        </p>
      </CardContent>
    </Card>
  );
}
