"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import { toast } from "sonner";
import { Plus } from "lucide-react";
import { Card, CardHeader, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import {
  Collapsible,
  CollapsibleTrigger,
  CollapsibleContent,
} from "@/components/ui/collapsible";
import {
  Table,
  TableHeader,
  TableBody,
  TableRow,
  TableHead,
  TableCell,
} from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import SpinnerFullPage from "@/components/spinner-full-page";
import toLocaleTime from "@/utils/to-locale-time";
import {
  createIdToken,
  revokeToken,
  getTokenByProjectId,
  validateToken as validateTokenApi,
} from "@/services/credential-manager-service";
import { getProjects } from "@/services/core-api-service";
import { externalLinks, portalLinkMap } from "@/lib/external-links";
import { getEnvironment } from "@/lib/config";

interface Project {
  uuid: string;
  name: string;
  active: boolean;
  memberships: { is_token_holder: boolean };
  project_type?: string;
}

interface TokenRecord {
  token_hash: string;
  comment: string;
  created_at: string;
  expires_at: string;
  state: string;
  created_from: string;
  // Set only for an agent token (POST /tokens/create_agent)
  actor?: string;
  parent_token_hash?: string;
}

function isLive(token: TokenRecord): boolean {
  return token.state !== "Revoked" && token.state !== "Expired";
}

const SCOPE_OPTIONS = [
  { id: 1, value: "all", display: "All" },
  { id: 2, value: "cf", display: "Control Framework" },
  { id: 3, value: "mf", display: "Measurement Framework" },
];

function getErrorMessage(error: unknown, fallbackMessage: string): string {
  try {
    const err = error as { response?: { data?: { errors?: Array<{ details?: string; message?: string }> } } };
    if (
      err?.response?.data?.errors &&
      Array.isArray(err.response.data.errors) &&
      err.response.data.errors.length > 0
    ) {
      const firstError = err.response.data.errors[0];
      return firstError.details || firstError.message || fallbackMessage;
    }
  } catch {
    // fall through
  }
  return fallbackMessage;
}

function getTokenStateBg(state: string): string {
  if (state === "Revoked" || state === "Expired")
    return "bg-fabric-danger-bg text-fabric-danger-fg";
  if (state === "Valid" || state === "Refreshed")
    return "bg-fabric-success-bg text-fabric-success-fg";
  return "bg-fabric-info-bg text-fabric-info-fg";
}

function getTokenStateVariant(state: string) {
  if (state === "Revoked" || state === "Expired") return "destructive";
  if (state === "Valid" || state === "Refreshed") return "default";
  return "secondary";
}

async function copyToClipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Fallback for non-HTTPS contexts
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    const success = document.execCommand("copy");
    document.body.removeChild(textarea);
    return success;
  }
}

export default function CredentialManagerPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [createTokenResult, setCreateTokenResult] = useState("");
  const [tokenList, setTokenList] = useState<TokenRecord[]>([]);
  const [createSuccess, setCreateSuccess] = useState(false);
  const [createCopySuccess, setCreateCopySuccess] = useState(false);
  const [listSuccess, setListSuccess] = useState(false);
  const [selectedCreateScope, setSelectedCreateScope] = useState("all");
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [isTokenHolder, setIsTokenHolder] = useState(false);
  const [validateTokenValue, setValidateTokenValue] = useState("");
  const [isTokenValid, setIsTokenValid] = useState(false);
  const [validateSuccess, setValidateSuccess] = useState(false);
  const [decodedToken, setDecodedToken] = useState("");
  const [tokenMsg, setTokenMsg] = useState("");
  const [inputLifetime, setInputLifetime] = useState(4);
  const [selectLifetimeUnit, setSelectLifetimeUnit] = useState("hours");
  const [tokenComment, setTokenComment] = useState("Created via GUI");
  const [showFullPageSpinner, setShowFullPageSpinner] = useState(false);
  const [spinnerMessage, setSpinnerMessage] = useState("");
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [hashCopied, setHashCopied] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState("fabric");

  const portalLink = portalLinkMap[getEnvironment()];

  const isCommentValid = tokenComment.length >= 10 && tokenComment.length <= 100;

  const fabricProjects = useMemo(
    () => projects.filter((p) => p.project_type !== "service").sort((a, b) => a.name.localeCompare(b.name)),
    [projects]
  );

  const serviceProjects = useMemo(
    () => projects.filter((p) => p.project_type === "service").sort((a, b) => a.name.localeCompare(b.name)),
    [projects]
  );

  const isServiceTab = activeTab === "service";

  const listTokens = useCallback(async (projectId: string) => {
    try {
      const res = await getTokenByProjectId(projectId);
      setListSuccess(true);
      setTokenList(res.data.data);
    } catch (ex) {
      const errorMessage = getErrorMessage(ex, "Failed to get tokens.");
      toast.error(errorMessage);
    }
  }, []);

  const resetForm = useCallback(() => {
    setCreateSuccess(false);
    setCreateCopySuccess(false);
    setCreateTokenResult("");
    setInputLifetime(4);
    setSelectLifetimeUnit("hours");
    setSelectedCreateScope("all");
    setTokenComment("Created via GUI");
  }, []);

  const selectProject = useCallback((project: Project) => {
    setSelectedProjectId(project.uuid);
    setIsTokenHolder(project.memberships.is_token_holder);
    listTokens(project.uuid);
  }, [listTokens]);

  useEffect(() => {
    async function loadProjects() {
      try {
        const userId = sessionStorage.getItem("cmUserID");
        if (!userId) return;
        const { data: res } = await getProjects(userId);
        const allProjects: Project[] = res.results;
        const loadedProjects = allProjects.filter((p: Project) => p.active);
        setProjects(loadedProjects);
        // Default to Service tab if user has service projects, otherwise FABRIC
        const fabric = loadedProjects.filter((p) => p.project_type !== "service").sort((a, b) => a.name.localeCompare(b.name));
        const service = loadedProjects.filter((p) => p.project_type === "service").sort((a, b) => a.name.localeCompare(b.name));
        if (service.length > 0) {
          setActiveTab("service");
          setSelectedProjectId(service[0].uuid);
          setIsTokenHolder(service[0].memberships.is_token_holder);
          listTokens(service[0].uuid);
        } else if (fabric.length > 0) {
          setActiveTab("fabric");
          setSelectedProjectId(fabric[0].uuid);
          setIsTokenHolder(fabric[0].memberships.is_token_holder);
          listTokens(fabric[0].uuid);
        }
      } catch (ex) {
        const errorMessage = getErrorMessage(
          ex,
          "Failed to load user's project information. Please reload this page."
        );
        toast.error(errorMessage);
      }
    }
    loadProjects();
  }, [listTokens]);

  // Token lifetime limit is 9 weeks: 1512 hours / 63 days / 9 weeks.
  const maxLifetimeForUnit = (unit: string): number => {
    if (unit === "days") return 63;
    if (unit === "weeks") return 9;
    return 1512;
  };

  const clampLifetime = (value: number, unit: string): number =>
    Math.min(Math.max(value, 1), maxLifetimeForUnit(unit));

  const parseTokenLifetime = (): number => {
    const lifetime = clampLifetime(inputLifetime, selectLifetimeUnit);
    if (selectLifetimeUnit === "days") return lifetime * 24;
    if (selectLifetimeUnit === "weeks") return lifetime * 24 * 7;
    return lifetime;
  };

  const handleCreateToken = async (e: React.FormEvent) => {
    e.preventDefault();
    setShowFullPageSpinner(true);
    const tokenTypeLabel = isServiceTab ? "Service Token" : "Resource Token";
    setSpinnerMessage(`Creating ${tokenTypeLabel}...`);
    try {
      const lifetime = parseTokenLifetime();
      const { data: res } = await createIdToken(
        selectedProjectId,
        selectedCreateScope,
        lifetime,
        tokenComment
      );
      setCreateCopySuccess(false);
      setCreateSuccess(true);
      setCreateTokenResult(JSON.stringify(res.data[0], undefined, 4));
      setShowFullPageSpinner(false);
      setSpinnerMessage("");
      listTokens(selectedProjectId);
      toast.success(`${tokenTypeLabel} created successfully.`);
    } catch (ex) {
      setShowFullPageSpinner(false);
      setSpinnerMessage("");
      const errorMessage = getErrorMessage(ex, "Failed to create token.");
      toast.error(errorMessage);
    }
  };

  const handleRevokeToken = async (tokenHash: string) => {
    try {
      await revokeToken("identity", tokenHash);
      listTokens(selectedProjectId);
      toast.success("Token revoked successfully.");
    } catch (ex) {
      const errorMessage = getErrorMessage(ex, "Failed to revoke token.");
      toast.error(errorMessage);
    }
  };

  const handleValidateToken = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const { data: res } = await validateTokenApi(validateTokenValue);
      setValidateSuccess(true);
      setIsTokenValid(true);
      setDecodedToken(res.token);
      setTokenMsg("Token is validated.");
    } catch (ex) {
      setValidateSuccess(true);
      setIsTokenValid(false);
      setDecodedToken("");
      const errorMessage = getErrorMessage(ex, "Failed to validate token.");
      toast.error(errorMessage);
    }
  };

  const handleCopyToken = async (e: React.MouseEvent) => {
    e.preventDefault();
    const success = await copyToClipboard(createTokenResult);
    if (success) setCreateCopySuccess(true);
  };

  const handleCopyHash = async (hash: string) => {
    const success = await copyToClipboard(hash);
    if (success) {
      setHashCopied(hash);
      setTimeout(() => setHashCopied(null), 2000);
    }
  };

  const handleDownloadToken = (e: React.MouseEvent) => {
    e.preventDefault();
    const blob = new Blob([createTokenResult], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "id_token.json";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const handleSelectProject = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const project = projects.find((p) => p.uuid === e.target.value);
    if (!project) return;
    resetForm();
    selectProject(project);
  };

  const handleTabChange = (tab: string) => {
    setActiveTab(tab);
    resetForm();
    setListSuccess(false);
    setTokenList([]);
    const tabProjects = tab === "service" ? serviceProjects : fabricProjects;
    if (tabProjects.length > 0) {
      selectProject(tabProjects[0]);
    } else {
      setSelectedProjectId("");
      setIsTokenHolder(false);
    }
  };

  if (showFullPageSpinner) {
    return (
      <div className="w-full">
        <SpinnerFullPage showSpinner text={spinnerMessage} />
      </div>
    );
  }

  const renderProjectSelector = (projectList: Project[], idSuffix: string) => (
    <div className="mb-4">
      <Label className="flex-wrap leading-snug" htmlFor={`project-select-${idSuffix}`}>
        Select Project
        <span className="ml-1 text-xs text-muted-foreground font-normal">
          (only active projects are shown — if your project is missing, verify it is active on{" "}
          <a href={portalLink} target="_blank" rel="noreferrer" className="underline">
            FABRIC Portal
          </a>)
        </span>
      </Label>
      <select
        id={`project-select-${idSuffix}`}
        className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-[15px] transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
        value={selectedProjectId}
        onChange={handleSelectProject}
      >
        {projectList.map((project) => (
          <option key={project.uuid} value={project.uuid}>
            {project.name}
          </option>
        ))}
      </select>
    </div>
  );

  const renderTokenForm = (isService: boolean) => (
    <form onSubmit={handleCreateToken}>
      <div className="grid grid-cols-2 gap-3 items-end md:grid-cols-12 md:gap-4">
        <div className="md:col-span-2">
          <Label htmlFor={`lifetime-${isService ? "service" : "fabric"}`}>Lifetime</Label>
          <Input
            id={`lifetime-${isService ? "service" : "fabric"}`}
            type="number"
            min={1}
            max={maxLifetimeForUnit(selectLifetimeUnit)}
            disabled={!isTokenHolder}
            value={inputLifetime}
            onChange={(e) =>
              setInputLifetime(clampLifetime(parseInt(e.target.value) || 1, selectLifetimeUnit))
            }
          />
        </div>
        <div className="md:col-span-2">
          <Label htmlFor={`lifetime-unit-${isService ? "service" : "fabric"}`}>Unit</Label>
          <select
            id={`lifetime-unit-${isService ? "service" : "fabric"}`}
            className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-[15px] transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            value={selectLifetimeUnit}
            onChange={(e) => {
              const unit = e.target.value;
              setSelectLifetimeUnit(unit);
              setInputLifetime((prev) => clampLifetime(prev, unit));
            }}
            disabled={!isTokenHolder}
          >
            <option value="hours">Hours</option>
            <option value="days">Days</option>
            <option value="weeks">Weeks</option>
          </select>
        </div>
        <div className="md:col-span-3">
          <Label htmlFor={`comment-${isService ? "service" : "fabric"}`}>
            Comment
            <span className={`ml-1 text-xs ${isCommentValid ? "text-muted-foreground" : "text-fabric-danger-fg"}`}>
              ({tokenComment.length}/100, min 10)
            </span>
          </Label>
          <Input
            id={`comment-${isService ? "service" : "fabric"}`}
            type="text"
            minLength={10}
            maxLength={100}
            value={tokenComment}
            onChange={(e) => setTokenComment(e.target.value)}
          />
        </div>
        <div className="md:col-span-3">
          <Label htmlFor={`scope-${isService ? "service" : "fabric"}`}>Select Scope</Label>
          <select
            id={`scope-${isService ? "service" : "fabric"}`}
            className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-[15px] transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            value={selectedCreateScope}
            onChange={(e) => setSelectedCreateScope(e.target.value)}
          >
            {SCOPE_OPTIONS.map((option) => (
              <option key={option.id} value={option.value}>
                {option.display}
              </option>
            ))}
          </select>
        </div>
        <div className="col-span-2 flex justify-end">
          <Button
            type="submit"
            disabled={createSuccess || !isCommentValid}
            // The portal's action button: outlined, with an icon. Which kind
            // of token it makes is said by the label and the banner above.
            className="border border-fabric-blue bg-fabric-surface text-fabric-blue hover:bg-fabric-blue-tint hover:text-fabric-blue"
          >
            <Plus aria-hidden="true" />
            {isService ? "Create Service Token" : "Create Resource Token"}
          </Button>
        </div>
      </div>
    </form>
  );

  const renderTokenResult = () => {
    if (!createSuccess) return null;
    return (
      <div className="mt-2">
        <Card>
          <CardHeader className="flex flex-row gap-2 bg-muted/50 py-3 px-4">
            <Button
              variant="outline"
              size="sm"
              onClick={handleCopyToken}
              className="border-fabric-primary text-fabric-blue"
            >
              Copy
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={handleDownloadToken}
              className="border-fabric-primary text-fabric-blue"
            >
              Download
            </Button>
          </CardHeader>
          <CardContent className="pt-4">
            <Textarea
              id="createTokenTextArea"
              defaultValue={createTokenResult}
              rows={6}
              readOnly
            />
            {createCopySuccess && (
              <Alert className="bg-fabric-success-bg border-fabric-success-tint-border mt-2">
                <AlertDescription>Copied to clipboard successfully!</AlertDescription>
              </Alert>
            )}
          </CardContent>
        </Card>
        <div className="bg-fabric-gold-tint border border-fabric-gold-tint-border text-fabric-ink-body p-4 mb-2 mt-2 flex items-center justify-between">
          <span>
            If you need to use multiple tokens in parallel in e.g. separate
            API sessions, please log out and log back in to generate new
            tokens.
          </span>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setCreateSuccess(false);
              setCreateCopySuccess(false);
              setCreateTokenResult("");
            }}
            className="border-fabric-success text-fabric-success-fg hover:bg-fabric-success hover:text-white ml-4 shrink-0"
          >
            Create Another Token
          </Button>
        </div>
      </div>
    );
  };

  const renderTokenList = () => (
    <div className="mt-4">
      <h2 className="section-title mb-2">Tokens for this project</h2>
      {listSuccess && tokenList.length > 0 ? (
        <div className="border border-fabric-border bg-fabric-surface overflow-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Token Hash</TableHead>
                <TableHead>Comment</TableHead>
                <TableHead>Created At</TableHead>
                <TableHead>Expires At</TableHead>
                <TableHead>State</TableHead>
                <TableHead>From</TableHead>
                <TableHead>Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {tokenList.map((token, index) => (
                <TableRow key={index}>
                  <TableCell className="max-w-[200px]">
                    <button
                      type="button"
                      onClick={() => handleCopyHash(token.token_hash)}
                      className="truncate block max-w-full font-mono text-xs text-left hover:text-fabric-blue cursor-pointer"
                      title="Click to copy full hash"
                    >
                      {hashCopied === token.token_hash ? (
                        <span className="text-fabric-success-fg">Copied!</span>
                      ) : (
                        token.token_hash
                      )}
                    </button>
                  </TableCell>
                  <TableCell>
                    {token.actor === "agent" && (
                      <div className="flex items-center gap-2 mb-1">
                        <Badge
                          variant="outline"
                          className="bg-fabric-info-bg text-fabric-info-fg"
                          title="Agent token: minted for an AI agent from one of your tokens. It is revoked when its parent token is revoked."
                        >
                          Agent
                        </Badge>
                        {token.parent_token_hash && (
                          <button
                            type="button"
                            onClick={() => handleCopyHash(token.parent_token_hash!)}
                            className="font-mono text-xs text-fabric-ink-body hover:text-fabric-blue cursor-pointer"
                            title="Parent token hash. Click to copy."
                          >
                            {hashCopied === token.parent_token_hash ? (
                              <span className="text-fabric-success-fg">Copied!</span>
                            ) : (
                              `from ${token.parent_token_hash.slice(0, 8)}…`
                            )}
                          </button>
                        )}
                      </div>
                    )}
                    {token.comment}
                  </TableCell>
                  <TableCell>{toLocaleTime(token.created_at)}</TableCell>
                  <TableCell>{toLocaleTime(token.expires_at)}</TableCell>
                  <TableCell>
                    <Badge
                      variant={getTokenStateVariant(token.state)}
                      className={getTokenStateBg(token.state)}
                    >
                      {token.state}
                    </Badge>
                  </TableCell>
                  <TableCell>{token.created_from}</TableCell>
                  <TableCell>
                    {isLive(token) && (
                      <AlertDialog>
                        <AlertDialogTrigger asChild>
                          <Button
                            variant="outline"
                            size="sm"
                            className="border-fabric-danger text-fabric-danger-fg hover:bg-fabric-danger hover:text-white"
                          >
                            Revoke
                          </Button>
                        </AlertDialogTrigger>
                        <AlertDialogContent>
                          <AlertDialogHeader>
                            <AlertDialogTitle>Revoke Token</AlertDialogTitle>
                            <AlertDialogDescription>
                              Are you sure you want to revoke this token? Any applications
                              using this token will lose access. This action cannot be undone.
                              {/* Not a count: the list is paged, so it may not hold every agent token */}
                              {token.actor !== "agent" &&
                                " Any agent tokens minted from it are revoked too."}
                            </AlertDialogDescription>
                          </AlertDialogHeader>
                          <AlertDialogFooter>
                            <AlertDialogCancel>Cancel</AlertDialogCancel>
                            <AlertDialogAction
                              onClick={() => handleRevokeToken(token.token_hash)}
                              className="bg-destructive text-white hover:bg-fabric-danger-hover"
                            >
                              Revoke
                            </AlertDialogAction>
                          </AlertDialogFooter>
                        </AlertDialogContent>
                      </AlertDialog>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      ) : (
        <div className="bg-fabric-blue-tint border border-fabric-blue-tint-border text-fabric-ink-body p-4 my-2">
          No tokens available for the selected project.
        </div>
      )}
    </div>
  );

  return (
    <div className="w-full">
      <h1 className="mb-3">Manage Tokens</h1>
      {projects.length === 0 && (
        <div className="bg-fabric-gold-tint border border-fabric-gold-tint-border text-fabric-ink-body p-3.5">
          <p>
            To manage tokens, you have to be in a project first:
          </p>
          <ul className="list-disc pl-6">
            <li>
              If you are a{" "}
              <a
                href={externalLinks.learnArticleStarterQuestions}
                target="_blank"
                rel="noreferrer"
              >
                professor or research staff member at your institution
              </a>
              , please{" "}
              <a href={portalLink} target="_blank" rel="noreferrer">
                request to be FABRIC Project Lead
              </a>{" "}
              from FABRIC Portal &rarr; User Profile &rarr; My Roles &amp;
              Projects page then you can create a project.
            </li>
            <li>
              If you are a{" "}
              <a
                href={externalLinks.learnArticleStarterQuestions}
                target="_blank"
                rel="noreferrer"
              >
                student or other contributor
              </a>
              , please ask your project lead to add you to a project.
            </li>
          </ul>
        </div>
      )}

      {projects.length > 0 && (
        <div>
          <div className="bg-fabric-blue-tint border border-fabric-blue-tint-border text-fabric-ink px-3.5 py-2.5 mb-3 text-xs">
            Please consult{" "}
            <a
              href={externalLinks.learnArticleFabricTokens}
              target="_blank"
              rel="noreferrer"
            >
              this guide
            </a>{" "}
            for obtaining and using FABRIC API tokens.
          </div>

          <Tabs value={activeTab} onValueChange={handleTabChange}>
            <TabsList>
              <TabsTrigger value="fabric">Resource Tokens</TabsTrigger>
              <TabsTrigger value="service">Service Tokens</TabsTrigger>
            </TabsList>

            {/* FABRIC Tokens tab */}
            <TabsContent value="fabric">
              {fabricProjects.length === 0 ? (
                <div className="bg-fabric-gold-tint border border-fabric-gold-tint-border text-fabric-ink-body p-4 my-2">
                  You don&apos;t have any resource projects. To create tokens for resource access and slice provisioning,{" "}
                  <a href={portalLink} target="_blank" rel="noreferrer" className="underline">
                    join or create a project on FABRIC Portal
                  </a>.
                </div>
              ) : (
                <>
                  {renderProjectSelector(fabricProjects, "fabric")}

                  {/* FABRIC token info banner */}
                  <div
                    className={`p-3.5 my-2 text-fabric-ink-body [&_a]:text-fabric-ink [&_a]:underline ${
                      isTokenHolder
                        ? "bg-fabric-success-bg border border-fabric-success-tint-border"
                        : "bg-fabric-gold-tint border border-fabric-gold-tint-border"
                    }`}
                  >
                    <div className="flex items-center gap-2 mb-1">
                      <Badge className="bg-fabric-success-bg text-fabric-success-fg">Resource Token</Badge>
                      <span className="font-semibold">Resource project selected</span>
                    </div>
                    {!isTokenHolder ? (
                      <span>
                        This will create a <strong>Resource Token</strong> with resource access.
                        The default token lifetime is 4 hours. To obtain{" "}
                        <a
                          href={externalLinks.learnArticleLonglivedTokens}
                          target="_blank"
                          rel="noreferrer"
                        >
                          long-lived tokens
                        </a>{" "}
                        for the selected project, please request access from{" "}
                        <a href={portalLink} target="_blank" rel="noreferrer">
                          FABRIC Portal
                        </a>
                        .
                      </span>
                    ) : (
                      <span>
                        This will create a <strong>Resource Token</strong> with resource access.
                        You have access to{" "}
                        <a
                          href={externalLinks.learnArticleLonglivedTokens}
                          target="_blank"
                          rel="noreferrer"
                        >
                          long-lived tokens
                        </a>{" "}
                        for this project. The lifetime limit is 9 weeks.
                      </span>
                    )}
                  </div>

                  {renderTokenForm(false)}
                  {renderTokenResult()}
                  {renderTokenList()}
                </>
              )}
            </TabsContent>

            {/* Service Tokens tab */}
            <TabsContent value="service">
              {serviceProjects.length === 0 ? (
                <div className="bg-fabric-gold-tint border border-fabric-gold-tint-border text-fabric-ink-body p-4 my-2">
                  You don&apos;t have any service projects. Contact your project lead to be added to a service project,
                  or visit the{" "}
                  <a href={portalLink} target="_blank" rel="noreferrer" className="underline">
                    FABRIC Portal
                  </a>{" "}
                  for more information.
                </div>
              ) : (
                <>
                  {renderProjectSelector(serviceProjects, "service")}

                  {/* Service token info banner */}
                  <div className={`p-3.5 my-2 text-fabric-ink-body [&_a]:text-fabric-ink [&_a]:underline ${
                    isTokenHolder
                      ? "bg-fabric-blue-tint border border-fabric-blue-tint-border"
                      : "bg-fabric-blue-tint border border-fabric-blue-tint-border"
                  }`}>
                    <div className="flex items-center gap-2 mb-1">
                      <Badge className="bg-fabric-info-bg text-fabric-info-fg">Service Token</Badge>
                      <span className="font-semibold">Service project selected</span>
                    </div>
                    {!isTokenHolder ? (
                      <span>
                        This will create a <strong>Service Token</strong>. Service tokens are used for
                        service-to-service authentication and <strong>do not allow slice provisioning or
                        resource access</strong>. The default token lifetime is 4 hours.
                        If you need to provision slices or access FABRIC resources,
                        switch to the Resource Tokens tab.
                      </span>
                    ) : (
                      <span>
                        This will create a <strong>Service Token</strong>. Service tokens are used for
                        service-to-service authentication and <strong>do not allow slice provisioning or
                        resource access</strong>. You have access to{" "}
                        <a
                          href={externalLinks.learnArticleLonglivedTokens}
                          target="_blank"
                          rel="noreferrer"
                        >
                          long-lived tokens
                        </a>{" "}
                        for this project. The lifetime limit is 9 weeks. If you need to provision slices
                        or access FABRIC resources, switch to the Resource Tokens tab.
                      </span>
                    )}
                  </div>

                  {renderTokenForm(true)}
                  {renderTokenResult()}
                  {renderTokenList()}
                </>
              )}
            </TabsContent>
          </Tabs>

          {/* Advanced: Validate token */}
          <Collapsible open={advancedOpen} onOpenChange={setAdvancedOpen} className="mt-6">
            <CollapsibleTrigger asChild>
              <button
                type="button"
                className="section-title flex items-center gap-2 cursor-pointer hover:text-fabric-blue transition-colors"
              >
                <svg
                  className={`h-4 w-4 transition-transform ${advancedOpen ? "rotate-90" : ""}`}
                  xmlns="http://www.w3.org/2000/svg"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="m9 18 6-6-6-6"/>
                </svg>
                Advanced
              </button>
            </CollapsibleTrigger>
            <CollapsibleContent>
              <div className="mt-3">
                <h4 className="section-title mb-2">Validate Identity Token</h4>
                <Card>
                  <CardHeader className="bg-muted/50 py-3 px-4">
                    Paste the token to validate:
                  </CardHeader>
                  <CardContent className="pt-4">
                    <Textarea
                      rows={3}
                      id="validateTokenTextArea"
                      value={validateTokenValue}
                      onChange={(e) => {
                        setValidateTokenValue(e.target.value);
                        setValidateSuccess(false);
                        setIsTokenValid(false);
                      }}
                    />
                  </CardContent>
                </Card>

                {validateSuccess && isTokenValid && (
                  <>
                    <Alert className="bg-fabric-success-bg border-fabric-success-tint-border mt-2">
                      <AlertDescription>{tokenMsg}</AlertDescription>
                    </Alert>
                    <div className="mt-2">
                      <Label>Decoded Token:</Label>
                      <Textarea
                        rows={6}
                        value={JSON.stringify(decodedToken, undefined, 4)}
                        readOnly
                        className="font-mono text-sm"
                      />
                    </div>
                  </>
                )}

                {validateSuccess &&
                  !isTokenValid &&
                  validateTokenValue !== "" && (
                    <Alert variant="destructive" className="mt-2">
                      <AlertDescription>Token is invalid!</AlertDescription>
                    </Alert>
                  )}

                <Button
                  variant="outline"
                  className="mt-3 border-fabric-primary text-fabric-blue hover:bg-fabric-primary hover:text-white"
                  onClick={handleValidateToken}
                  disabled={!validateTokenValue.trim()}
                >
                  Validate Token
                </Button>
              </div>
            </CollapsibleContent>
          </Collapsible>
        </div>
      )}
    </div>
  );
}
