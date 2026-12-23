import { useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { setAdminJwt } from "@/lib/queryClient";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";
import { KeyRound } from "lucide-react";

export function AdminUnlock({ onUnlocked, children }: { onUnlocked: () => void; children?: ReactNode }) {
  const { toast } = useToast();
  const [adminToken, setAdminToken] = useState("");
  const [busy, setBusy] = useState(false);

  const unlock = async () => {
    setBusy(true);
    try {
      const response = await api.post("/api/auth/token", { admin_token: adminToken });
      setAdminJwt(response.token);
      setAdminToken("");
      toast({ title: "Unlocked", description: "Admin session active for 12 hours." });
      onUnlocked();
    } catch (error) {
      const unset = error instanceof Error && error.message.startsWith("503");
      toast({
        title: "Unlock failed",
        description: unset
          ? "Set ADMIN_TOKEN and JWT_SECRET to long random strings (32+ characters) in this app's environment, then restart it."
          : "That admin token was not accepted.",
        variant: "destructive",
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="max-w-md">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <KeyRound className="h-4 w-4" /> Admin unlock
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-sm text-muted-foreground">
          {children ?? (
            <>
              Review the exact request before deciding. Approval never enables LIVE
              or grants standing permission. Unlock with your operator token.
            </>
          )}
        </p>
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); unlock(); }}>
        <Label htmlFor="admin-token">Admin token</Label>
        <Input
          id="admin-token"
          type="password"
          value={adminToken}
          onChange={(e) => setAdminToken(e.target.value)}
          placeholder="ADMIN_TOKEN"
        />
        <Button type="submit" disabled={busy || !adminToken}>
          Unlock
        </Button>
        </form>
      </CardContent>
    </Card>
  );
}
