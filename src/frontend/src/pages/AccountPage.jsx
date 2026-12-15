import { useEffect, useRef, useState } from "react";
import {
  Camera, CheckCircle2, ChevronRight, Eye, EyeOff,
  KeyRound, Loader2, Mail, Save, Shield, Trash2, Upload, UserRound,
} from "lucide-react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { ApiError } from "../lib/api";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

/* ─── Shared sub-components ─── */

function FieldLabel({ children, htmlFor }) {
  return (
    <label
      className="text-[14px] font-semibold text-[#3D3D3D]"
      htmlFor={htmlFor}
    >
      {children}
    </label>
  );
}

function StyledInput({ id, type = "text", value, onChange, readOnly = false, placeholder, icon: Icon, minLength, autoComplete }) {
  return (
    <div className="relative">
      {Icon && (
        <Icon
          aria-hidden="true"
          size={16}
          className="absolute left-3.5 top-1/2 -translate-y-1/2 text-[#6B6B6B] pointer-events-none"
        />
      )}
      <input
        autoComplete={autoComplete}
        className="h-11 w-full border border-[#E6E6E6] bg-white px-3.5 text-[14px] text-[#0A0A0A] outline-none transition-colors focus:border-[#0A0A0A]"
        id={id}
        minLength={minLength}
        onChange={onChange}
        placeholder={placeholder}
        readOnly={readOnly}
        style={{
          borderRadius: "10px",
          paddingLeft: Icon ? "2.75rem" : "0.875rem",
          ...(readOnly
            ? { background: "#F8F8F8", color: "#6B6B6B", cursor: "default" }
            : {}),
        }}
        type={type}
        value={value}
      />
    </div>
  );
}

function PasswordInput({ id, value, onChange, placeholder, minLength, autoComplete }) {
  const [showPassword, setShowPassword] = useState(false);
  return (
    <div className="relative">
      <KeyRound
        aria-hidden="true"
        size={16}
        className="absolute left-3.5 top-1/2 -translate-y-1/2 text-[#6B6B6B] pointer-events-none"
      />
      <input
        autoComplete={autoComplete}
        className="h-11 w-full border border-[#E6E6E6] bg-white pl-[2.75rem] pr-11 text-[14px] text-[#0A0A0A] outline-none transition-colors focus:border-[#0A0A0A]"
        id={id}
        minLength={minLength}
        onChange={onChange}
        placeholder={placeholder}
        style={{ borderRadius: "10px" }}
        type={showPassword ? "text" : "password"}
        value={value}
      />
      <button
        aria-label={showPassword ? "Hide password" : "Show password"}
        className="absolute right-3 top-1/2 -translate-y-1/2 flex items-center justify-center w-7 h-7 text-[#6B6B6B] bg-transparent border-none cursor-pointer hover:text-[#3D3D3D] transition-colors"
        onClick={() => setShowPassword((prev) => !prev)}
        type="button"
        style={{ borderRadius: "6px" }}
      >
        {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
      </button>
    </div>
  );
}

function StatusMessage({ type, children }) {
  if (!children) return null;
  const styles = {
    error: {
      bg: "#FFEDEA",
      border: "#F3C4C1",
      color: "#C4242A",
    },
    success: {
      bg: "#DCFAE5",
      border: "#B7E4C7",
      color: "#2E7D32",
    },
  };
  const s = styles[type] || styles.error;
  return (
    <div
      className="flex items-center gap-2 px-4 py-3 text-[14px] font-medium"
      role={type === "error" ? "alert" : "status"}
      style={{
        borderRadius: "10px",
        background: s.bg,
        border: `1px solid ${s.border}`,
        color: s.color,
      }}
    >
      {children}
    </div>
  );
}

function AuthMethodBadge({ icon: Icon, label, active }) {
  return (
    <div
      className="flex items-center gap-2.5 px-4 py-3 border"
      style={{
        borderRadius: "10px",
        background: active ? "#DCFAE5" : "#F8F8F8",
        borderColor: active ? "#B7E4C7" : "#E6E6E6",
      }}
    >
      <div
        className="w-8 h-8 flex items-center justify-center shrink-0"
        style={{
          borderRadius: "8px",
          background: active
            ? "rgba(22, 163, 74, 0.1)"
            : "rgba(132, 142, 156, 0.1)",
        }}
      >
        <Icon
          size={16}
          style={{ color: active ? "#2E7D32" : "#6B6B6B" }}
        />
      </div>
      <div className="min-w-0">
        <p className="text-[14px] font-semibold text-[#0A0A0A] m-0">
          {label}
        </p>
        <p
          className="text-[12px] m-0 mt-0.5"
          style={{ color: active ? "#2E7D32" : "#6B6B6B" }}
        >
          {active ? "Connected" : "Not connected"}
        </p>
      </div>
      {active && (
        <CheckCircle2
          size={16}
          className="ml-auto shrink-0"
          style={{ color: "#2E7D32" }}
        />
      )}
    </div>
  );
}

/* ─── Main AccountPage ─── */

export function AccountPage() {
  const {
    changePassword,
    setPassword,
    updateProfile,
    uploadAvatar,
    removeAvatar,
    resendVerificationEmail,
    user,
    logout
  } = useAuth();
  const [displayName, setDisplayName] = useState(user?.display_name ?? "");
  const [profileStatus, setProfileStatus] = useState("");
  const [profileError, setProfileError] = useState("");
  const [isSavingProfile, setIsSavingProfile] = useState(false);
  const [isSendingVerification, setIsSendingVerification] = useState(false);
  const [verificationStatus, setVerificationStatus] = useState("");
  const [verificationError, setVerificationError] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordStatus, setPasswordStatus] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [isChangingPassword, setIsChangingPassword] = useState(false);
  const [isSettingPassword, setIsSettingPassword] = useState(false);
  const [isUploadingAvatar, setIsUploadingAvatar] = useState(false);
  const [avatarError, setAvatarError] = useState("");
  const [avatarSuccess, setAvatarSuccess] = useState("");
  const avatarInputRef = useRef(null);

  useEffect(() => {
    setDisplayName(user?.display_name ?? "");
  }, [user?.display_name]);

  function handleAccountError(error, setError, fallbackMessage = "This account action could not be completed.") {
    if (error instanceof ApiError && error.status === 401) {
      logout();
      return;
    }
    setError(error.message || fallbackMessage);
  }

  async function handleResendVerification() {
    setVerificationError("");
    setVerificationStatus("");
    setIsSendingVerification(true);
    try {
      const result = await resendVerificationEmail();
      if (result?.already_verified) {
        setVerificationStatus("Your email address is already verified.");
      } else if (result?.email_sent) {
        setVerificationStatus("Verification email sent. Please check your inbox.");
      } else if (result?.provider === "disabled") {
        setVerificationError("Email delivery is not enabled on this server yet.");
      } else {
        setVerificationError(
          `Verification email could not be delivered${result?.provider ? ` via ${result.provider}` : ""}. Please try again later.`
        );
      }
    } catch (error) {
      handleAccountError(error, setVerificationError, "Verification email could not be sent.");
    } finally {
      setIsSendingVerification(false);
    }
  }

  async function handleProfileSubmit(event) {
    event.preventDefault();
    const nextDisplayName = displayName.trim();
    if (!nextDisplayName) {
      setProfileStatus("");
      setProfileError("Display name is required.");
      return;
    }

    setProfileError("");
    setProfileStatus("");
    setIsSavingProfile(true);

    try {
      await updateProfile({ display_name: nextDisplayName });
      setProfileStatus("Profile updated successfully.");
    } catch (error) {
      handleAccountError(error, setProfileError, "Profile could not be updated.");
    } finally {
      setIsSavingProfile(false);
    }
  }

  async function handlePasswordSubmit(event) {
    event.preventDefault();
    setPasswordError("");
    setPasswordStatus("");

    if (newPassword.length < 8) {
      setPasswordError("New password must be at least 8 characters.");
      return;
    }

    setIsChangingPassword(true);

    try {
      await changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword("");
      setNewPassword("");
      setPasswordStatus("Password changed successfully.");
    } catch (error) {
      handleAccountError(error, setPasswordError, "Password could not be changed.");
    } finally {
      setIsChangingPassword(false);
    }
  }

  async function handleSetPasswordSubmit(event) {
    event.preventDefault();
    setPasswordError("");
    setPasswordStatus("");

    if (newPassword.length < 8) {
      setPasswordError("New password must be at least 8 characters.");
      return;
    }

    if (!newPassword.trim()) {
      setPasswordError("New password cannot be blank.");
      return;
    }

    if (newPassword.length > 128) {
      setPasswordError("New password must be at most 128 characters.");
      return;
    }

    if (newPassword !== confirmPassword) {
      setPasswordError("Passwords do not match.");
      return;
    }

    setIsSettingPassword(true);

    try {
      await setPassword({ new_password: newPassword });
      setNewPassword("");
      setConfirmPassword("");
      setPasswordStatus("Password set successfully.");
    } catch (error) {
      handleAccountError(error, setPasswordError, "Password could not be set.");
    } finally {
      setIsSettingPassword(false);
    }
  }

  const hasPassword = Boolean(user?.has_password);
  const googleLinked = Boolean(user?.google_linked);
  const initial = (user?.display_name || user?.email || "U")[0]?.toUpperCase();
  const avatarUrl = user?.avatar_url ? `${API_BASE_URL}${user.avatar_url}` : null;
  const memberSince = user?.created_at
    ? new Date(user.created_at).toLocaleDateString("en-US", {
      month: "long",
      year: "numeric",
    })
    : "—";

  async function handleAvatarUpload(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    // reset input so same file can be re-selected
    event.target.value = "";

    const maxSize = 5 * 1024 * 1024;
    if (file.size > maxSize) {
      setAvatarError("Image must be smaller than 5 MB.");
      return;
    }
    const allowed = ["image/jpeg", "image/png", "image/webp", "image/gif"];
    if (!allowed.includes(file.type)) {
      setAvatarError("Only JPEG, PNG, WebP, and GIF images are accepted.");
      return;
    }

    setAvatarError("");
    setAvatarSuccess("");
    setIsUploadingAvatar(true);
    try {
      await uploadAvatar(file);
      setAvatarSuccess("Avatar updated!");
      setTimeout(() => setAvatarSuccess(""), 3000);
    } catch (err) {
      handleAccountError(err, setAvatarError, "Upload failed.");
    } finally {
      setIsUploadingAvatar(false);
    }
  }

  async function handleAvatarRemove() {
    setAvatarError("");
    setAvatarSuccess("");
    setIsUploadingAvatar(true);
    try {
      await removeAvatar();
      setAvatarSuccess("Avatar removed.");
      setTimeout(() => setAvatarSuccess(""), 3000);
    } catch (err) {
      handleAccountError(err, setAvatarError, "Remove failed.");
    } finally {
      setIsUploadingAvatar(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#F8F8F8]">
      <div className="max-w-[820px] mx-auto px-6 py-10">
        {/* Breadcrumb */}
        <nav className="flex items-center gap-1.5 text-[14px] text-[#6B6B6B] mb-6">
          <Link
            to="/dashboard"
            className="hover:text-[#0A0A0A] transition-colors no-underline text-[#6B6B6B]"
          >
            Dashboard
          </Link>
          <ChevronRight size={14} className="opacity-50" />
          <span className="text-[#0A0A0A] font-semibold">Account</span>
        </nav>

        {/* Profile header card */}
        <div
          className="bg-white border border-[#E6E6E6] p-6 mb-6"
          style={{
            borderRadius: "16px",
            boxShadow: "none",
          }}
        >
          <div className="flex items-center gap-5">
            {/* Avatar */}
            <div className="relative group">
              <input
                ref={avatarInputRef}
                type="file"
                accept="image/jpeg,image/png,image/webp,image/gif"
                className="hidden"
                onChange={handleAvatarUpload}
                aria-label="Upload avatar"
              />
              {avatarUrl ? (
                <img
                  src={avatarUrl}
                  alt={`${user?.display_name || "User"} avatar`}
                  className="w-20 h-20 object-cover shrink-0"
                  style={{ borderRadius: "50%", border: "3px solid #0A0A0A" }}
                />
              ) : (
                <div
                  className="w-20 h-20 bg-[#EEEEEE] flex items-center justify-center text-[#0A0A0A] font-semibold text-2xl shrink-0"
                  style={{ borderRadius: "50%" }}
                >
                  {initial}
                </div>
              )}
              {/* Hover overlay */}
              <button
                type="button"
                aria-label="Change avatar"
                className="absolute inset-0 bg-black/40 flex items-center justify-center opacity-0 group-hover:opacity-100 focus:opacity-100 transition-opacity cursor-pointer disabled:cursor-wait border-0 p-0"
                style={{ borderRadius: "50%" }}
                onClick={() => !isUploadingAvatar && avatarInputRef.current?.click()}
                disabled={isUploadingAvatar}
                title="Change avatar"
              >
                {isUploadingAvatar ? (
                  <Loader2 size={22} className="text-white animate-spin" />
                ) : (
                  <Camera size={22} className="text-white" />
                )}
              </button>
              {/* Remove button */}
              {avatarUrl && !isUploadingAvatar && (
                <button
                  type="button"
                  onClick={handleAvatarRemove}
                  title="Remove avatar"
                  aria-label="Remove avatar"
                  className="absolute -bottom-1 -right-1 w-7 h-7 flex items-center justify-center bg-white border border-[#E6E6E6] hover:bg-red-50 hover:border-red-300 transition-colors"
                  style={{ borderRadius: "50%" }}
                >
                  <Trash2 size={13} className="text-[#6B6B6B] hover:text-red-500" />
                </button>
              )}
            </div>

            {/* Name + meta */}
            <div className="min-w-0 flex-1">
              <h1 className="text-[22px] sm:text-[24px] font-semibold text-[#0A0A0A] m-0">
                {user?.display_name || "User"}
              </h1>
              <p className="text-[14px] text-[#6B6B6B] m-0 mt-1">
                {user?.email}
              </p>
              <div className="flex flex-wrap items-center gap-3 mt-2">
                <span
                  className="inline-flex items-center gap-1 px-2.5 py-0.5 text-[12px] font-semibold "
                  style={{
                    borderRadius: "6px",
                    background: "#EEEEEE",
                    color: "#3D3D3D",
                  }}
                >
                  Member since {memberSince}
                </span>
                {user?.email_verified === true && (
                  <span
                    className="inline-flex items-center gap-1 px-2.5 py-0.5 text-[12px] font-semibold"
                    style={{
                      borderRadius: "6px",
                      background: "#DCFAE5",
                      color: "#2E7D32",
                    }}
                  >
                    <CheckCircle2 size={12} /> Email verified
                  </span>
                )}
                {user?.email_verified === false && (
                  <button
                    type="button"
                    onClick={handleResendVerification}
                    disabled={isSendingVerification}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 text-[12px] font-semibold border border-[#E6E6E6] bg-[#FFF8E6] text-[#8A5A00] hover:bg-[#FEF0C7] transition-colors cursor-pointer disabled:opacity-60"
                    style={{ borderRadius: "6px" }}
                  >
                    <Mail size={12} />
                    {isSendingVerification ? "Sending..." : "Verify email"}
                  </button>
                )}
              </div>
              {verificationError && (
                <p role="alert" className="text-[12px] text-red-500 m-0 mt-1.5 font-medium">
                  {verificationError}
                </p>
              )}
              {verificationStatus && (
                <p role="status" className="text-[12px] text-emerald-600 m-0 mt-1.5 font-medium">
                  {verificationStatus}
                </p>
              )}
              {/* Avatar upload feedback */}
              {avatarError && (
                <p className="text-[12px] text-red-500 m-0 mt-1.5 font-medium">{avatarError}</p>
              )}
              {avatarSuccess && (
                <p className="text-[12px] text-emerald-600 m-0 mt-1.5 font-medium flex items-center gap-1">
                  <CheckCircle2 size={13} /> {avatarSuccess}
                </p>
              )}
            </div>
          </div>
        </div>

        {/* Two-column grid for Profile + Security */}
        <div className="grid gap-6 lg:grid-cols-2">
          {/* ─── Profile Section ─── */}
          <div
            className="bg-white border border-[#E6E6E6]"
            style={{
              borderRadius: "16px",
              boxShadow: "none",
            }}
          >
            {/* Section header */}
            <div className="flex items-center gap-3 px-6 py-4 border-b border-[#F0F0F0]">
              <div
                className="w-9 h-9 flex items-center justify-center shrink-0"
                style={{
                  borderRadius: "10px",
                  background: "#EEEEEE",
                }}
              >
                <UserRound size={18} className="text-[#0A0A0A]" />
              </div>
              <div>
                <h2 className="text-[15px] font-semibold text-[#0A0A0A] m-0">
                  Profile
                </h2>
                <p className="text-[12px] text-[#6B6B6B] m-0 mt-0.5">
                  Your public display information
                </p>
              </div>
            </div>

            {/* Form */}
            <form className="p-6 flex flex-col gap-5" onSubmit={handleProfileSubmit}>
              <div className="flex flex-col gap-1.5">
                <FieldLabel htmlFor="account-display-name">
                  Display Name
                </FieldLabel>
                <StyledInput
                  autoComplete="name"
                  id="account-display-name"
                  icon={UserRound}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="Your name"
                  value={displayName}
                />
              </div>

              <div className="flex flex-col gap-1.5">
                <FieldLabel htmlFor="account-email">Email Address</FieldLabel>
                <StyledInput
                  autoComplete="email"
                  icon={Mail}
                  id="account-email"
                  readOnly
                  type="email"
                  value={user?.email ?? ""}
                />
                <p className="text-[12px] text-[#6B6B6B] m-0 ml-1">
                  Email cannot be changed
                </p>
              </div>

              <StatusMessage type="error">{profileError}</StatusMessage>
              <StatusMessage type="success">{profileStatus}</StatusMessage>

              <div className="pt-1">
                <button
                  className="inline-flex h-10 items-center gap-2 px-5 border-none text-[14px] font-semibold cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                  disabled={isSavingProfile}
                  style={{
                    borderRadius: "10px",
                    background: "#141414",
                    color: "#FFFFFF",
                    transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease",
                  }}
                  type="submit"
                  onMouseEnter={(e) => {
                    e.currentTarget.style.background = "#2E2E2E";
                    e.currentTarget.style.transform = "translateY(-1px)";
                    e.currentTarget.style.boxShadow =
                      "0 4px 12px rgba(0,0,0,0)";
                  }}
                  onMouseLeave={(e) => {
                    e.currentTarget.style.background = "#141414";
                    e.currentTarget.style.transform = "translateY(0)";
                    e.currentTarget.style.boxShadow = "none";
                  }}
                >
                  <Save aria-hidden="true" size={15} />
                  {isSavingProfile ? "Saving..." : "Save Changes"}
                </button>
              </div>
            </form>
          </div>

          {/* ─── Security Section ─── */}
          <div
            className="bg-white border border-[#E6E6E6]"
            style={{
              borderRadius: "16px",
              boxShadow: "none",
            }}
          >
            {/* Section header */}
            <div className="flex items-center gap-3 px-6 py-4 border-b border-[#F0F0F0]">
              <div
                className="w-9 h-9 flex items-center justify-center shrink-0"
                style={{
                  borderRadius: "10px",
                  background: "#EEEEEE",
                }}
              >
                <Shield size={18} className="text-[#0A0A0A]" />
              </div>
              <div>
                <h2 className="text-[15px] font-semibold text-[#0A0A0A] m-0">
                  Security
                </h2>
                <p className="text-[12px] text-[#6B6B6B] m-0 mt-0.5">
                  Sign-in methods &amp; password
                </p>
              </div>
            </div>

            <div className="p-6 flex flex-col gap-5">
              {/* Auth methods */}
              <div>
                <p className="text-[12px] font-semibold text-[#6B6B6B] m-0 mb-2.5">
                  Sign-in Methods
                </p>
                <div className="flex flex-col gap-2">
                  <AuthMethodBadge
                    active={hasPassword}
                    icon={KeyRound}
                    label="Password"
                  />
                  <AuthMethodBadge
                    active={googleLinked}
                    icon={() => (
                      <svg
                        height="16"
                        viewBox="0 0 18 18"
                        width="16"
                        xmlns="http://www.w3.org/2000/svg"
                      >
                        <path
                          d="M17.64 9.2c0-.637-.057-1.251-.164-1.84H9v3.481h4.844c-.209 1.125-.843 2.078-1.796 2.717v2.258h2.908c1.702-1.567 2.684-3.874 2.684-6.615z"
                          fill="#4285F4"
                        />
                        <path
                          d="M9 18c2.43 0 4.467-.806 5.956-2.18l-2.908-2.259c-.806.54-1.837.86-3.048.86-2.344 0-4.328-1.584-5.036-3.711H.957v2.332A8.997 8.997 0 009 18z"
                          fill="#34A853"
                        />
                        <path
                          d="M3.964 10.71A5.41 5.41 0 013.682 9c0-.593.102-1.17.282-1.71V4.958H.957A8.996 8.996 0 000 9c0 1.452.348 2.827.957 4.042l3.007-2.332z"
                          fill="#FBBC05"
                        />
                        <path
                          d="M9 3.58c1.321 0 2.508.454 3.44 1.345l2.582-2.58C13.463.891 11.426 0 9 0A8.997 8.997 0 00.957 4.958L3.964 7.29C4.672 5.163 6.656 3.58 9 3.58z"
                          fill="#EA4335"
                        />
                      </svg>
                    )}
                    label="Google"
                  />
                </div>
              </div>

              {/* Change password form */}
              {hasPassword ? (
                <form
                  className="flex flex-col gap-4 pt-2 border-t border-[#F0F0F0]"
                  onSubmit={handlePasswordSubmit}
                >
                  <p className="text-[12px] font-semibold text-[#6B6B6B] m-0">
                    Change Password
                  </p>

                  <div className="flex flex-col gap-1.5">
                    <FieldLabel htmlFor="account-current-password">
                      Current Password
                    </FieldLabel>
                    <PasswordInput
                      autoComplete="current-password"
                      id="account-current-password"
                      onChange={(e) => setCurrentPassword(e.target.value)}
                      placeholder="Enter current password"
                      value={currentPassword}
                    />
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <FieldLabel htmlFor="account-new-password">
                      New Password
                    </FieldLabel>
                    <PasswordInput
                      autoComplete="new-password"
                      id="account-new-password"
                      minLength={8}
                      onChange={(e) => setNewPassword(e.target.value)}
                      placeholder="At least 8 characters"
                      value={newPassword}
                    />
                  </div>

                  <StatusMessage type="error">{passwordError}</StatusMessage>
                  <StatusMessage type="success">
                    {passwordStatus}
                  </StatusMessage>

                  <div className="pt-1">
                    <button
                      className="inline-flex h-10 items-center gap-2 px-5 border border-[#E6E6E6] bg-white text-[14px] font-semibold text-[#0A0A0A] cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                      disabled={isChangingPassword}
                      style={{
                        borderRadius: "10px",
                        transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease",
                      }}
                      type="submit"
                      onMouseEnter={(e) => {
                        e.currentTarget.style.background = "#F8F8F8";
                        e.currentTarget.style.borderColor = "#D4D4D4";
                      }}
                      onMouseLeave={(e) => {
                        e.currentTarget.style.background = "#FFFFFF";
                        e.currentTarget.style.borderColor = "#E6E6E6";
                      }}
                    >
                      <KeyRound aria-hidden="true" size={15} />
                      {isChangingPassword
                        ? "Updating..."
                        : "Update Password"}
                    </button>
                  </div>
                </form>
              ) : googleLinked ? (
                <form
                  className="flex flex-col gap-4 pt-2 border-t border-[#F0F0F0]"
                  onSubmit={handleSetPasswordSubmit}
                >
                  <div>
                    <p className="text-[12px] font-semibold text-[#6B6B6B] m-0">
                      Set a password
                    </p>
                    <p className="text-[12px] text-[#6B6B6B] m-0 mt-1">
                      Add a password so you can also sign in with your email and password.
                    </p>
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <FieldLabel htmlFor="account-set-new-password">
                      New Password
                    </FieldLabel>
                    <PasswordInput
                      autoComplete="new-password"
                      id="account-set-new-password"
                      minLength={8}
                      onChange={(e) => setNewPassword(e.target.value)}
                      placeholder="At least 8 characters"
                      value={newPassword}
                    />
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <FieldLabel htmlFor="account-confirm-password">
                      Confirm Password
                    </FieldLabel>
                    <PasswordInput
                      autoComplete="new-password"
                      id="account-confirm-password"
                      minLength={8}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      placeholder="Re-enter new password"
                      value={confirmPassword}
                    />
                  </div>

                  <StatusMessage type="error">{passwordError}</StatusMessage>
                  <StatusMessage type="success">
                    {passwordStatus}
                  </StatusMessage>

                  <div className="pt-1">
                    <button
                      className="inline-flex h-10 items-center gap-2 px-5 border border-[#E6E6E6] bg-white text-[14px] font-semibold text-[#0A0A0A] cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                      disabled={isSettingPassword}
                      style={{
                        borderRadius: "10px",
                        transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease",
                      }}
                      type="submit"
                      onMouseEnter={(e) => {
                        e.currentTarget.style.background = "#F8F8F8";
                        e.currentTarget.style.borderColor = "#D4D4D4";
                      }}
                      onMouseLeave={(e) => {
                        e.currentTarget.style.background = "#FFFFFF";
                        e.currentTarget.style.borderColor = "#E6E6E6";
                      }}
                    >
                      <KeyRound aria-hidden="true" size={15} />
                      {isSettingPassword ? "Setting..." : "Set Password"}
                    </button>
                  </div>
                </form>
              ) : (
                <div
                  className="border border-[#E6E6E6] px-4 py-4"
                  style={{
                    borderRadius: "10px",
                    background: "#F8F8F8",
                  }}
                >
                  <p className="text-[14px] font-semibold text-[#3D3D3D] m-0">
                    Password sign-in is not enabled
                  </p>
                  <p className="text-[12px] text-[#6B6B6B] m-0 mt-1">
                    Local password setup is not available for this account.
                  </p>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
