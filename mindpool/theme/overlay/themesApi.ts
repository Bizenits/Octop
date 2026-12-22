/**
 * Overlay of dashboard/src/api/modules/themes.ts.
 *
 * Upstream (still in 1.0.3b14) posts the theme ZIP through `request()`, which forces
 * `Content-Type: application/json`, so the server cannot find the `file`
 * field and answers 422. Send it as multipart instead.
 */
import { requestUpload } from "../../../dashboard/src/api/request.ts";
import {
  themesApi as upstreamThemesApi,
  type ThemeItemView,
} from "../../../dashboard/src/api/modules/themes.ts";

export * from "../../../dashboard/src/api/modules/themes.ts";

export const themesApi: typeof upstreamThemesApi = {
  ...upstreamThemesApi,
  upload: (file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return requestUpload<ThemeItemView>("/admin/themes/upload", formData);
  },
};
