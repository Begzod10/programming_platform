/** Summative tests are for Turon school students only (not Gennis, not demo).
 * `user` is the /student/me (or stored login) payload: it carries is_turon / is_demo. */
export const canTakeSummative = (user) => !!(user && user.is_turon && !user.is_demo);
