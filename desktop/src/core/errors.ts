/** Errors the API answers with a status, like the Python app's: a ValueError (the player asked for
 * something that can't be done) is 400, a PermissionError (not theirs to change) is 403. */
export class UserError extends Error {
  readonly status: number = 400;
}
export class ForbiddenError extends Error {
  readonly status: number = 403;
}
