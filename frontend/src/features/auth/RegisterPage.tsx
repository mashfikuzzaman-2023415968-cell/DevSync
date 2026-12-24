import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useNavigate, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import { AuthLayout } from "@/components/AuthLayout";
import { Alert } from "@/components/ui/Feedback";
import { Button } from "@/components/ui/Button";
import { RadioGroup } from "@/components/ui/Choice";
import { Field } from "@/components/ui/Field";
import { PasswordMeter } from "@/components/ui/PasswordMeter";
import { Skeleton } from "@/components/ui/Display";
import {
  AcceptanceBoxes,
  allTicked,
  NO_BOXES,
  versionsOf,
} from "@/features/policies/AcceptanceBoxes";
import { usePolicies } from "@/features/policies/api";
import { useLogin, useRegister } from "./api";
import { applyFieldErrors, messageFor } from "./errors";
import { Honeypot } from "./Honeypot";
import { PASSWORD_RULES } from "./PasswordRules";
import { registerSchema, type RegisterValues } from "./schemas";
import { useBotCheck } from "./useBotCheck";

type Role = "CLIENT" | "DEVELOPER";

const ROLES: { value: Role; title: string; text: string }[] = [
  {
    value: "CLIENT",
    title: "I want to hire a team",
    text: "Plan a project, get a balanced team and pay by milestone.",
  },
  {
    value: "DEVELOPER",
    title: "I want to find work",
    text: "Bid on projects, join teams and build a reputation from real work.",
  },
];

export default function RegisterPage() {
  const [params] = useSearchParams();
  const preset = params.get("role")?.toUpperCase();
  const [role, setRole] = useState<Role | null>(
    preset === "CLIENT" || preset === "DEVELOPER" ? preset : null,
  );
  const [step, setStep] = useState<1 | 2>(role ? 2 : 1);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();
  const register = useRegister();
  const policies = usePolicies();
  const [boxes, setBoxes] = useState(NO_BOXES);
  const [unticked, setUnticked] = useState(false);
  const login = useLogin();
  const bot = useBotCheck();
  const form = useForm<RegisterValues>({
    resolver: zodResolver(registerSchema),
    defaultValues: { phone: "+880" },
  });
  const password = useWatch({ control: form.control, name: "password" });

  const checkBoxes = () => {
    const ok = allTicked(boxes) && policies.data !== undefined;
    setUnticked(!ok);
    return ok;
  };
  const submit = form.handleSubmit(async (values) => {
    if (!checkBoxes() || !role || !policies.data) return;
    setError(null);
    try {
      const bots = await bot.fields(true);
      await register.mutateAsync({
        ...values,
        phone: values.phone.replace(/[\s-]/g, ""),
        role,
        accept_policy: true,
        accept_role: true,
        policy_versions: versionsOf(policies.data),
        ...bots,
      });
      // The answer is the same whether or not the email exists; signing in proves it was ours.
      const signIn = async (withCaptcha: boolean) =>
        login.mutateAsync({
          email: values.email,
          password: values.password,
          ...(await bot.fields(withCaptcha)),
        });
      try {
        await signIn(false);
      } catch (e) {
        // On a shared network the IP may have recent failed sign-ins, so the server asks for the
        // check again; solve it rather than stranding a person whose account now exists.
        if (e instanceof ApiError && e.details.captcha_required === true) await signIn(true);
        else throw e;
      }
      void navigate("/verify", { replace: true });
    } catch (e) {
      if (e instanceof ApiError && e.code === "POLICY_VERSION_OUTDATED") {
        setBoxes(NO_BOXES);
        void policies.refetch();
      }
      if (!applyFieldErrors(e, form.setError, ["display_name", "email", "phone", "password"])) {
        setError(messageFor(e));
      }
    }
  }, checkBoxes);

  if (step === 1) {
    return (
      <AuthLayout title="Create your account" subtitle="First, what brings you to DevSync?">
        <RadioGroup
          legend="Account type"
          hideLegend
          cards
          value={role ?? ""}
          onValueChange={(v) => {
            setRole(v === "CLIENT" ? "CLIENT" : "DEVELOPER");
          }}
          options={ROLES.map((r) => ({ value: r.value, label: r.title, description: r.text }))}
        />
        <Button
          className="mt-6"
          full
          disabled={!role}
          onClick={() => {
            setStep(2);
          }}
        >
          Continue
        </Button>
        <p className="mt-6 text-body-sm text-text-muted">
          Already have an account?{" "}
          <Link to="/login" className="font-medium text-primary">
            Sign in
          </Link>
        </p>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Your details"
      subtitle={
        role === "CLIENT" ? "You’re signing up to hire a team." : "You’re signing up to find work."
      }
    >
      <form noValidate onSubmit={(e) => void submit(e)} className="space-y-5">
        {error ? <Alert tone="danger">{error}</Alert> : null}
        <Field
          label="Full name"
          autoComplete="name"
          enterKeyHint="next"
          error={form.formState.errors.display_name?.message}
          {...form.register("display_name")}
        />
        <Field
          label="Email"
          type="email"
          inputMode="email"
          autoComplete="email"
          enterKeyHint="next"
          error={form.formState.errors.email?.message}
          {...form.register("email")}
        />
        <Field
          label="Mobile number"
          type="tel"
          inputMode="tel"
          autoComplete="tel"
          hint="We’ll text you a 6-digit code. One account per number."
          enterKeyHint="next"
          error={form.formState.errors.phone?.message}
          {...form.register("phone")}
        />
        <div className="space-y-2">
          <Field
            label="Password"
            type="password"
            autoComplete="new-password"
            hint={PASSWORD_RULES}
            enterKeyHint="next"
            error={form.formState.errors.password?.message}
            {...form.register("password")}
          />
          <PasswordMeter password={password} />
        </div>
        {policies.isPending ? (
          <div role="status" aria-label="Loading the policies">
            <Skeleton className="h-36" />
          </div>
        ) : policies.isError ? (
          <Alert tone="danger" title="We couldn’t load the policies">
            <button
              type="button"
              className="min-h-11 font-medium underline"
              onClick={() => void policies.refetch()}
            >
              Try again
            </button>
          </Alert>
        ) : role ? (
          <AcceptanceBoxes
            list={policies.data}
            role={role}
            boxes={boxes}
            onChange={(b) => {
              setBoxes(b);
              setUnticked(false);
            }}
            error={unticked ? "Open the policy and tick both boxes to continue." : undefined}
          />
        ) : null}
        <Honeypot value={bot.honeypot} onChange={bot.setHoneypot} />
        <Button type="submit" full loading={form.formState.isSubmitting}>
          {bot.solving ? "Checking…" : "Create account"}
        </Button>
        <button
          type="button"
          className="min-h-11 text-body-sm text-primary"
          onClick={() => {
            setStep(1);
            setBoxes((b) => ({ ...b, role: false })); // the other role acknowledges other things
          }}
        >
          Change account type
        </button>
      </form>
    </AuthLayout>
  );
}
