import { Navigate } from "react-router-dom";

/**
 * OBSOLETE: password reset is now OTP-based and lives entirely on
 * /forgot-password. This stub only exists so any stray link/import doesn't
 * break — safe to delete.
 */
export default function ResetPassword() {
  return <Navigate to="/forgot-password" replace />;
}
