import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/lib/api";
import { getAdminJwt, setAdminJwt } from "@/lib/queryClient";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";
import { Check, X, KeyRound, LogOut, Compass, Target, ShieldCheck, History } from "lucide-react";

interface OperatorRequest {
  id: string;
  code: string;
  kind: string;
  priority: string;
  summary: string;
  rationale: string;
  payload: Record<string, unknown>;
  status: string;
  created_at: string;
  expires_at: string | null;
  strongest_objection: string;
}

interface OperatorQueue {
  count: number;
  requests: OperatorRequest[];
  batched_count: number;
  median_decision_latency_seconds: number | null;
}

interface DiscoveryProposal {
  id: string;
  kind: string;
  value: string;
  evidence: Record<string, unknown>;
  status: string;
  created_at: string;
}

interface GoalProposal {
  id: string;
  proposal: Record<string, unknown>;
  rationale: string;
  status: string;
  created_at: string;
}

function AdminUnlock({ onUnlocked }: { onUnlocked: () => void }) {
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
    } catch {
      toast({
        title: "Unlock failed",
        description: "That admin token was not accepted.",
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
          Review the exact request before deciding. Approval never enables LIVE
          or grants standing permission. Unlock with your operator token.
        </p>
        <Label htmlFor="admin-token">Admin token</Label>
        <Input
          id="admin-token"
          type="password"
          value={adminToken}
          onChange={(e) => setAdminToken(e.target.value)}
          placeholder="ADMIN_TOKEN"
        />
        <Button onClick={unlock} disabled={busy || !adminToken}>
          Unlock
        </Button>
      </CardContent>
    </Card>
  );
}

export default function Approvals() {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [unlocked, setUnlocked] = useState(() => Boolean(getAdminJwt()));

  const { data: discoveries } = useQuery<{ count: number; proposals: DiscoveryProposal[] }>({
    queryKey: ["/api/discoveries"],
    refetchInterval: 30000,
  });

  const { data: goals } = useQuery<{ count: number; proposals: GoalProposal[] }>({
    queryKey: ["/api/goals/proposals"],
    refetchInterval: 30000,
  });

  const { data: operatorPending } = useQuery<OperatorQueue>({
    queryKey: ["/api/operator/requests?status_filter=pending"],
    enabled: unlocked,
    refetchInterval: 30000,
  });

  const { data: operatorApproved } = useQuery<OperatorQueue>({
    queryKey: ["/api/operator/requests?status_filter=approved"],
    enabled: unlocked,
    refetchInterval: 60000,
  });

  const { data: operatorRejected } = useQuery<OperatorQueue>({
    queryKey: ["/api/operator/requests?status_filter=rejected"],
    enabled: unlocked,
    refetchInterval: 60000,
  });

  const { data: operatorExpired } = useQuery<OperatorQueue>({
    queryKey: ["/api/operator/requests?status_filter=expired"],
    enabled: unlocked,
    refetchInterval: 30000,
  });

  const handleAuthFailure = () => {
    setAdminJwt(null);
    setUnlocked(false);
    toast({
      title: "Session expired",
      description: "Unlock again with the admin token.",
      variant: "destructive",
    });
  };

  const decideDiscovery = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      api.post(`/api/discoveries/${id}/decision`, { approve }),
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: ["/api/discoveries"] });
      toast({
        title: variables.approve ? "Approved" : "Rejected",
        description: variables.approve
          ? "The agent's perception will widen on its next scan."
          : "The proposal was declined.",
      });
    },
    onError: handleAuthFailure,
  });

  const decideGoal = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      api.post(`/api/goals/proposals/${id}/decision`, { approve }),
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: ["/api/goals/proposals"] });
      toast({
        title: variables.approve ? "Approved" : "Rejected",
        description: variables.approve
          ? "The new OKR takes effect at the next planning cycle."
          : "The proposal was declined.",
      });
    },
    onError: handleAuthFailure,
  });

  const decideOperator = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      api.post("/api/operator/command", {
        command: `${approve ? "YES" : "NO"} ${id}`,
      }),
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({
        queryKey: ["/api/operator/requests?status_filter=pending"],
      });
      queryClient.invalidateQueries({
        queryKey: ["/api/operator/requests?status_filter=approved"],
      });
      queryClient.invalidateQueries({
        queryKey: ["/api/operator/requests?status_filter=rejected"],
      });
      toast({
        title: variables.approve ? "Approved" : "Rejected",
        description: variables.approve
          ? "Exactly this request was authorized — approval never widens standing autonomy."
          : "The request was declined.",
      });
    },
    onError: handleAuthFailure,
  });

  const pendingDiscoveries = discoveries?.proposals ?? [];
  const pendingGoals = goals?.proposals ?? [];
  const pendingOperator = operatorPending?.requests ?? [];
  const decidedOperator = [
    ...(operatorApproved?.requests ?? []),
    ...(operatorRejected?.requests ?? []),
    ...(operatorExpired?.requests ?? []),
  ].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 20);

  return (
    <div className="p-6 max-w-5xl mx-auto space-y-6">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-3xl font-bold text-foreground">Approvals</h1>
          <p className="text-muted-foreground mt-1">
            Review the content, exact scope, expiry and strongest objection.
            Your decision covers this request only.
          </p>
        </div>
        {unlocked && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setAdminJwt(null);
              setUnlocked(false);
            }}
          >
            <LogOut className="mr-2 h-4 w-4" /> Lock
          </Button>
        )}
      </div>

      {!unlocked && <AdminUnlock onUnlocked={() => setUnlocked(true)} />}

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4" />
            Risky actions awaiting your code
            <Badge variant="secondary">{pendingOperator.length}</Badge>
          </CardTitle>
        </CardHeader>
        <CardContent>
          {unlocked && <p className="text-sm text-muted-foreground mb-3">
            {operatorPending?.batched_count ?? 0} additional requests waiting · {operatorExpired?.count ?? 0} expired.
            {operatorPending?.median_decision_latency_seconds != null &&
              ` Median decision time: ${Math.round(operatorPending.median_decision_latency_seconds)} seconds.`}
          </p>}
          {pendingOperator.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              {unlocked ? "No active requests. Silence and queue overflow never authorize an action."
                : "Unlock to view the private approval queue."}
            </p>
          ) : (
            <div className="space-y-3">
              {pendingOperator.map((r) => (
                <div
                  key={r.id}
                  className="flex items-center justify-between p-3 border border-border rounded-lg"
                >
                  <div className="pr-4">
                    <div className="flex items-center gap-2 flex-wrap">
                      <Badge>{r.kind}</Badge>
                      <Badge variant="outline">{r.priority}</Badge>
                      <Badge variant="secondary" className="font-mono">
                        {r.code}
                      </Badge>
                      <span className="font-medium">{r.summary}</span>
                    </div>
                    {r.rationale && (
                      <p className="text-xs text-muted-foreground mt-1">{r.rationale}</p>
                    )}
                    <p className="text-xs mt-2">
                      Expires: {r.expires_at ? new Date(r.expires_at).toLocaleString() : "Missing; execution blocked"}
                    </p>
                    <p className="text-sm mt-2">
                      <strong>Strongest objection: </strong>{r.strongest_objection || "Not provided"}
                    </p>
                    <pre className="text-xs mt-2 whitespace-pre-wrap break-all rounded bg-muted p-3" aria-label="Exact approval payload">
                      {JSON.stringify(r.payload, null, 2)}
                    </pre>
                    <p className="text-xs text-muted-foreground mt-1">
                      Approval records a decision. A complete scoped grant and separate arming are still required for execution.
                    </p>
                  </div>
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      disabled={!unlocked || decideOperator.isPending || !r.expires_at || Date.parse(r.expires_at) <= Date.now()}
                      aria-label={`Approve request ${r.code}`}
                      onClick={() => decideOperator.mutate({ id: r.id, approve: true })}
                    >
                      <Check className="h-4 w-4" />
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!unlocked || decideOperator.isPending || !r.expires_at || Date.parse(r.expires_at) <= Date.now()}
                      aria-label={`Reject request ${r.code}`}
                      onClick={() => decideOperator.mutate({ id: r.id, approve: false })}
                    >
                      <X className="h-4 w-4" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <History className="h-4 w-4" />
            Decision history
            <Badge variant="secondary">{decidedOperator.length}</Badge>
          </CardTitle>
        </CardHeader>
        <CardContent>
          {decidedOperator.length === 0 ? (
            <p className="text-sm text-muted-foreground">No decisions recorded yet.</p>
          ) : (
            <div className="space-y-2">
              {decidedOperator.map((r) => (
                <div key={r.id} className="flex items-center gap-2 text-sm">
                  <Badge variant={r.status === "approved" ? "default" : "outline"}>
                    {r.status}
                  </Badge>
                  <Badge variant="outline">{r.kind}</Badge>
                  <span className="text-muted-foreground">{r.summary}</span>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Compass className="h-4 w-4" />
            Discovery proposals
            <Badge variant="secondary">{pendingDiscoveries.length}</Badge>
          </CardTitle>
        </CardHeader>
        <CardContent>
          {pendingDiscoveries.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No pending proposals. The daily discovery job files new voices and
              keywords here when real engagement earns them.
            </p>
          ) : (
            <div className="space-y-3">
              {pendingDiscoveries.map((p) => (
                <div
                  key={p.id}
                  className="flex items-center justify-between p-3 border border-border rounded-lg"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <Badge>{p.kind}</Badge>
                      <span className="font-medium">{p.value}</span>
                    </div>
                    <p className="text-xs text-muted-foreground mt-1">
                      {JSON.stringify(p.evidence)}
                    </p>
                  </div>
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      disabled={!unlocked || decideDiscovery.isPending}
                      onClick={() => decideDiscovery.mutate({ id: p.id, approve: true })}
                    >
                      <Check className="h-4 w-4" />
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!unlocked || decideDiscovery.isPending}
                      onClick={() => decideDiscovery.mutate({ id: p.id, approve: false })}
                    >
                      <X className="h-4 w-4" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Target className="h-4 w-4" />
            Goal proposals
            <Badge variant="secondary">{pendingGoals.length}</Badge>
          </CardTitle>
        </CardHeader>
        <CardContent>
          {pendingGoals.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No pending proposals. The planner files OKR adjustments here when
              performance suggests raising or reducing ambition.
            </p>
          ) : (
            <div className="space-y-3">
              {pendingGoals.map((p) => (
                <div
                  key={p.id}
                  className="flex items-center justify-between p-3 border border-border rounded-lg"
                >
                  <div className="pr-4">
                    <p className="text-sm font-medium">{p.rationale}</p>
                    <pre className="text-xs text-muted-foreground mt-1 whitespace-pre-wrap">
                      {JSON.stringify(p.proposal, null, 2)}
                    </pre>
                  </div>
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      disabled={!unlocked || decideGoal.isPending}
                      onClick={() => decideGoal.mutate({ id: p.id, approve: true })}
                    >
                      <Check className="h-4 w-4" />
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!unlocked || decideGoal.isPending}
                      onClick={() => decideGoal.mutate({ id: p.id, approve: false })}
                    >
                      <X className="h-4 w-4" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
