export function dateReadOnly(permissions) {
  return permissions?.can_modify === false;
}
