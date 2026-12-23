import { useEffect, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Redirect } from "wouter";
import { api } from "@/lib/api";
import { getAdminJwt, setAdminJwt } from "@/lib/queryClient";
import { AdminUnlock } from "@/components/admin-unlock";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Checkbox } from "@/components/ui/checkbox";
import { useToast } from "@/hooks/use-toast";
import { Check, Circle, Plus, Trash2 } from "lucide-react";

interface Status {
  complete: boolean;
  steps: { id: string; title: string; why: string; done: boolean }[];
  platforms: { platform: string; posting: string }[];
  machine: { repo: string; group: string; state: string; purpose: string; downloaded: boolean }[];
}

interface Answers {
  accounts: { platform: string; handle: string; language: string; owned: boolean }[];
  destination: string;
  budget_ceiling: number;
  source: {
    title: string; url: string; publisher: string; text: string;
    source_class: string; checked: boolean; topic: string; claim: string;
  };
}

const PLATFORMS = [
  "youtube", "x", "instagram", "tiktok", "facebook", "threads", "linkedin",
  "bluesky", "mastodon", "twitch", "pinterest", "reddit", "snapchat",
];
const SOURCE_TYPES = [
  "primary_government", "peer_reviewed_research", "academic_paper", "company_filing",
  "standards_body", "official_announcement", "credible_news", "specialist_media",
  "expert_commentary", "public_discussion", "community_signal",
];
const POSTING: Record<string, string> = {
  NOT_BUILT: "Shadow only. Posting to this platform isn't built yet.",
  NEEDS_LOGIN_KEYS: "Shadow only. Needs its login keys, then your approval.",
  NEEDS_YOUR_AUTHORIZATION: "Shadow only until you approve posting.",
};
const STATE: Record<string, string> = {
  LINKED: "Linked", SEPARATE: "Runs separately", REFERENCE: "Reference", EMPTY: "Empty so far",
};
const SKIP_KEY = "daleobanks-setup-later";
const selectClass =
  "h-10 w-full rounded-md border border-input bg-background px-3 text-sm";

/** Sends a first visit to Setup. "Do this later" is remembered for the session. */
export function FirstRun({ children }: { children: ReactNode }) {
  const { data } = useQuery<Status>({ queryKey: ["/api/onboarding"] });
  if (data && !data.complete && !sessionStorage.getItem(SKIP_KEY)) {
    return <Redirect to="/setup" />;
  }
  return <>{children}</>;
}

export default function Setup() {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [unlocked, setUnlocked] = useState(() => Boolean(getAdminJwt()));
  const [form, setForm] = useState<Answers | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saving, setSaving] = useState(false);
  const { data: status } = useQuery<Status>({ queryKey: ["/api/onboarding"] });

  const failed = (error: unknown) => {
    const text = error instanceof Error ? error.message : String(error);
    if (/^40[13]:/.test(text)) {
      setAdminJwt(null);
      setUnlocked(false);
      toast({ title: "Session expired", description: "Unlock again to continue.", variant: "destructive" });
      return;
    }
    let detail = text.replace(/^\d+:\s*/, "");
    try {
      const parsed = JSON.parse(detail).detail;
      if (typeof parsed === "string") detail = parsed;
    } catch { /* not JSON */ }
    toast({ title: "Not saved", description: detail, variant: "destructive" });
  };

  const load = () => {
    setLoadFailed(false);
    api.get("/api/onboarding/answers").then(setForm).catch((error) => {
      setLoadFailed(true);
      failed(error);
    });
  };
  useEffect(() => {
    if (unlocked) load();
  }, [unlocked]);

  const save = async () => {
    setSaving(true);
    try {
      queryClient.setQueryData(["/api/onboarding"], await api.post("/api/onboarding", form));
      setForm(await api.get("/api/onboarding/answers"));
      toast({ title: "Saved", description: "Your accounts are registered in shadow mode. Nothing was posted." });
    } catch (error) {
      failed(error);
    } finally {
      setSaving(false);
    }
  };

  const patch = (change: Partial<Answers>) => setForm((f) => f && { ...f, ...change });
  const patchAccount = (index: number, change: Partial<Answers["accounts"][number]>) =>
    form && patch({ accounts: form.accounts.map((a, i) => (i === index ? { ...a, ...change } : a)) });
  const patchSource = (change: Partial<Answers["source"]>) =>
    form && patch({ source: { ...form.source, ...change } });

  return (
    <div className="p-6 space-y-6 max-w-4xl">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Setup</h1>
          <p className="text-muted-foreground">
            Tell the machine what you own. Nothing here can post or spend. Never enter a social media password.
          </p>
        </div>
        {status && !status.complete && (
          <Button variant="outline" onClick={() => {
            sessionStorage.setItem(SKIP_KEY, "1");
            window.location.assign("/");
          }}>Do this later</Button>
        )}
      </div>

      <ul className="grid gap-3 sm:grid-cols-2">
        {status?.steps.map((step) => (
          <li key={step.id} className="flex gap-3 rounded-lg border p-3">
            {step.done
              ? <Check className="h-5 w-5 shrink-0 text-green-600" aria-label="Done" />
              : <Circle className="h-5 w-5 shrink-0 text-muted-foreground" aria-label="Not done" />}
            <div>
              <p className="font-medium">{step.title}</p>
              <p className="text-sm text-muted-foreground">{step.why}</p>
            </div>
          </li>
        ))}
      </ul>

      {!unlocked && (
        <AdminUnlock onUnlocked={() => setUnlocked(true)}>
          Unlock to enter your answers. Use the ADMIN_TOKEN you set in this app's environment.
        </AdminUnlock>
      )}
      {unlocked && !form && (loadFailed
        ? <Button variant="outline" onClick={load}>Try loading again</Button>
        : <p className="text-muted-foreground">Loading your answers…</p>)}

      {unlocked && form && (
        <form className="space-y-6" onSubmit={(e) => { e.preventDefault(); save(); }}>
          <Card>
            <CardHeader><CardTitle>Your social accounts</CardTitle></CardHeader>
            <CardContent className="space-y-4">
              {form.accounts.map((account, i) => {
                const posting = status?.platforms.find((p) => p.platform === account.platform)?.posting;
                return (
                  <div key={i} className="space-y-2 border-b pb-4">
                    <div className="grid gap-3 sm:grid-cols-[1fr_2fr_6rem_auto] items-end">
                      <div>
                        <Label htmlFor={`platform-${i}`}>Platform</Label>
                        <select id={`platform-${i}`} className={selectClass} value={account.platform}
                          onChange={(e) => patchAccount(i, { platform: e.target.value, owned: false })}>
                          {PLATFORMS.map((p) => <option key={p}>{p}</option>)}
                        </select>
                      </div>
                      <div>
                        <Label htmlFor={`handle-${i}`}>Exact handle</Label>
                        <Input id={`handle-${i}`} value={account.handle} placeholder="@uniimente"
                          onChange={(e) => patchAccount(i, { handle: e.target.value, owned: false })} />
                      </div>
                      <div>
                        <Label htmlFor={`language-${i}`}>Language</Label>
                        <Input id={`language-${i}`} value={account.language}
                          onChange={(e) => patchAccount(i, { language: e.target.value })} />
                      </div>
                      <Button type="button" variant="ghost" size="icon" aria-label={`Remove ${account.platform} ${account.handle}`}
                        onClick={() => patch({ accounts: form.accounts.filter((_, n) => n !== i) })}>
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                    <div className="flex items-center gap-2">
                      <Checkbox id={`owned-${i}`} checked={account.owned}
                        onCheckedChange={(v) => patchAccount(i, { owned: v === true })} />
                      <Label htmlFor={`owned-${i}`}>I own this account</Label>
                    </div>
                    {posting && <p className="text-sm text-muted-foreground">{POSTING[posting]}</p>}
                  </div>
                );
              })}
              <Button type="button" variant="outline" onClick={() => patch({
                accounts: [...form.accounts, { platform: "instagram", handle: "", language: "en", owned: false }],
              })}><Plus className="h-4 w-4 mr-2" />Add account</Button>
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle>Audience and budget</CardTitle></CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              <div>
                <Label htmlFor="destination">Email list or community you own</Label>
                <Input id="destination" value={form.destination} placeholder="Leave blank to decide later"
                  onChange={(e) => patch({ destination: e.target.value })} />
              </div>
              <div>
                <Label htmlFor="budget">Budget ceiling (USD)</Label>
                <Input id="budget" type="number" min="0" step="any" value={form.budget_ceiling}
                  onChange={(e) => patch({ budget_ceiling: e.target.valueAsNumber || 0 })} />
                <p className="mt-1 text-sm text-muted-foreground">Every spend still needs your approval.</p>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle>First source (optional)</CardTitle></CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              {([["topic", "Topic"], ["title", "Title"], ["publisher", "Publisher"], ["url", "Link"]] as const).map(([key, label]) => (
                <div key={key}>
                  <Label htmlFor={key}>{label}</Label>
                  <Input id={key} value={form.source[key]} onChange={(e) => patchSource({ [key]: e.target.value })} />
                </div>
              ))}
              <div className="sm:col-span-2">
                <Label htmlFor="claim">What it shows, in one sentence</Label>
                <Input id="claim" value={form.source.claim} onChange={(e) => patchSource({ claim: e.target.value })} />
              </div>
              <div className="sm:col-span-2">
                <Label htmlFor="text">The passage that supports it</Label>
                <Textarea id="text" value={form.source.text} onChange={(e) => patchSource({ text: e.target.value })} />
              </div>
              <div>
                <Label htmlFor="source-type">Type</Label>
                <select id="source-type" className={selectClass} value={form.source.source_class}
                  onChange={(e) => patchSource({ source_class: e.target.value })}>
                  {SOURCE_TYPES.map((t) => <option key={t} value={t}>{t.replace(/_/g, " ")}</option>)}
                </select>
              </div>
              <div className="flex items-center gap-2 self-end pb-2">
                <Checkbox id="checked" checked={form.source.checked}
                  onCheckedChange={(v) => patchSource({ checked: v === true })} />
                <Label htmlFor="checked">I read it and it supports this</Label>
              </div>
            </CardContent>
          </Card>

          <Button type="submit" disabled={saving}>{saving ? "Saving…" : "Save setup"}</Button>
        </form>
      )}

      <Card>
        <CardHeader><CardTitle>The whole machine</CardTitle></CardHeader>
        <CardContent className="divide-y">
          {status?.machine.map((item) => (
            <div key={item.repo} className="flex items-start justify-between gap-4 py-3">
              <div className="min-w-0">
                <p className="font-medium break-words">{item.repo}</p>
                <p className="text-sm text-muted-foreground">{item.purpose}</p>
              </div>
              <div className="flex shrink-0 flex-col items-end gap-1">
                <Badge variant={item.state === "LINKED" ? "default" : "secondary"}>{STATE[item.state]}</Badge>
                <span className="text-xs text-muted-foreground">{item.downloaded ? "Downloaded" : "Not downloaded"}</span>
              </div>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}
