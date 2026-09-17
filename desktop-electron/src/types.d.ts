/** Electron main が付与。`@types/node` だけのとき tsc 用。 */
declare namespace NodeJS {
  interface Process {
    resourcesPath: string;
  }
}
