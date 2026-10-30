package ru.itmo.highload.itemsservicehw1.monitoring;

import java.util.Comparator;
import java.util.HashSet;
import java.util.List;

import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.core.annotation.AnnotatedElementUtils;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerMapping;

@RestController
class HandlersController {

    private final RequestMappingHandlerMapping mappings;

    HandlersController(@Qualifier("requestMappingHandlerMapping") RequestMappingHandlerMapping mappings) {
        this.mappings = mappings;
    }

    @GetMapping("/handlers")
    List<Handler> getHandlers() {
        var handlers = new HashSet<Handler>();
        for (var entry : mappings.getHandlerMethods().entrySet()) {
            if (!AnnotatedElementUtils.hasAnnotation(entry.getValue().getBeanType(), RestController.class)) {
                continue;
            }

            var mapping = entry.getKey();
            for (String path : mapping.getPatternValues()) {
                if (HttpMetricsConfiguration.isBusinessPath(path)) {
                    mapping.getMethodsCondition().getMethods()
                            .forEach(method -> handlers.add(new Handler(method.name(), path)));
                }
            }
        }

        return handlers.stream()
                .sorted(Comparator.comparing(Handler::path).thenComparing(Handler::method))
                .toList();
    }

    record Handler(String method, String path) {
    }

}
